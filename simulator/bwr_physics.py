#!/usr/bin/env python3
"""3-Particle (Black / White / Red) Electrophoretic Physics Model & SSD1680 LUT Optimizer.

Models the physical dynamics inside a Waveshare Pico-ePaper-2.66-B (SSD1680)
microcapsule so LUT waveforms, border drives, fast wipes, and 50-cycle red-creep
stability can be simulated and optimized before flashing to the Pico.

Physical mechanisms modeled:
  1. Three pigment ensembles in z in [0, 1] (z=1 viewing top, z=0 rear electrode):
       - White (TiO2, negative charge): fast mobility, low threshold (~2.0V)
       - Black (Carbon, strong positive): fast mobility, HIGH threshold (~7.8V)
       - Red (Iron oxide, weak positive, heavy): slow mobility (~0.19x), LOW threshold (~2.2V)
  2. Effective field: V_eff = V_source - V_COM (decoded straight from LUT bytes 154..158)
  3. Wall adhesion / baking (static friction rises under prolonged DC pressing;
     broken rapidly by high-frequency bipolar AC shake!)
  4. Ionic double-layer screening (weakens continuous DC drift; relaxes during pauses,
     explaining why 2-stage Auto Polish clears white better than 1 long pulse!)
  5. Steric white-cap hindrance (buried Red at z=0 faces heavy drag pushing through
     a packed White cap at +5V alone -> lifting with +15V Black first, then short
     -15V Black drop, then +5V VSH2 produces vibrant Red much faster!)

Usage:
  python3 simulator/bwr_physics.py                 # validate + evaluate current driver LUTs
  python3 simulator/bwr_physics.py --optimize      # search Pareto-optimal B/W, wipe & red-border LUTs
"""

from __future__ import annotations

import argparse
import math
import sys
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]

# Frame rate lookup calibrated on real Waveshare 2.66-B SSD1680 hardware
FR_HZ = (10.0, 20.0, 30.0, 42.0, 55.0, 82.0, 100.0, 125.0)


# ---------------------------------------------------------------------------
# SSD1680 Register Decoders (exact byte mappings)
# ---------------------------------------------------------------------------

def decode_vsh1(code: int) -> float:
    """SSD1680 0x04 byte 1: 0x23 = 9.0V, 0.2V/step (0x41 = +15.0V)."""
    return 9.0 + (int(code) - 0x23) * 0.2


def decode_vsh2(code: int) -> float:
    """SSD1680 0x04 byte 2: secondary positive rail for Red (~+5.0V at 0xA8/0xB0)."""
    # Standard BWR VSH2 codes (0xA8..0xB4) sit in the +4.8V..+5.6V red window
    return 5.0 + ((int(code) & 0x1F) - 0x10) * 0.1


def decode_vsl(code: int) -> float:
    """SSD1680 0x04 byte 3: 0x0A = -5.0V, -0.25V/LSB (0x32 = -15.0V)."""
    return -5.0 - (int(code) - 0x0A) * 0.25


def decode_vcom(code: int) -> float:
    """SSD1680 0x2C: -0.025V/LSB (0x36 = -1.35V, 0x24 = -0.90V)."""
    return -int(code) * 0.025


def decode_lut_pulses(lut: bytes, lut_index: int) -> list[tuple[float, float]]:
    """Decode one LUT channel (0..3) of a 159-byte SSD1680 LUT into (voltage_V, duration_s)."""
    vsh1 = decode_vsh1(lut[155])
    vsh2 = decode_vsh2(lut[156])
    vsl = decode_vsl(lut[157])
    vcom = decode_vcom(lut[158])
    v_map = (0.0, vsh1, vsl, vsh2)

    pulses: list[tuple[float, float]] = []
    for group in range(12):
        base = 60 + group * 7
        tp_a, tp_b, sr_ab, tp_c, tp_d, sr_cd, rp = lut[base:base + 7]
        if tp_a == 0 and tp_b == 0 and tp_c == 0 and tp_d == 0:
            continue
        fr_byte = lut[144 + group // 2]
        fr_code = (fr_byte >> (4 if group % 2 == 0 else 0)) & 0x07
        hz = FR_HZ[fr_code]
        vs = lut[lut_index * 12 + group]
        va = v_map[(vs >> 6) & 3]
        vb = v_map[(vs >> 4) & 3]
        vc = v_map[(vs >> 2) & 3]
        vd = v_map[vs & 3]
        for _ in range(rp + 1):
            for _ in range(sr_ab + 1):
                if tp_a:
                    pulses.append((va - vcom if va != 0.0 else 0.0, tp_a / hz))
                if tp_b:
                    pulses.append((vb - vcom if vb != 0.0 else 0.0, tp_b / hz))
            for _ in range(sr_cd + 1):
                if tp_c:
                    pulses.append((vc - vcom if vc != 0.0 else 0.0, tp_c / hz))
                if tp_d:
                    pulses.append((vd - vcom if vd != 0.0 else 0.0, tp_d / hz))
    return pulses


def lut_total_ms(lut: bytes) -> float:
    total = 0.0
    for group in range(12):
        base = 60 + group * 7
        tp_a, tp_b, sr_ab, tp_c, tp_d, sr_cd, rp = lut[base:base + 7]
        frames = ((tp_a + tp_b) * (sr_ab + 1) + (tp_c + tp_d) * (sr_cd + 1)) * (rp + 1)
        if frames == 0:
            continue
        fr_byte = lut[144 + group // 2]
        fr_code = (fr_byte >> (4 if group % 2 == 0 else 0)) & 0x07
        total += frames / FR_HZ[fr_code]
    return total * 1000.0


# ---------------------------------------------------------------------------
# 3-Particle Microcapsule State & Physics Engine
# ---------------------------------------------------------------------------

@dataclass
class BWRParams:
    """Physical parameters calibrated to Waveshare Pico-ePaper-2.66-B (SSD1680)."""
    # Threshold voltages |V_eff| (V)
    v_th_w: float = 2.0
    v_th_b: float = 7.8     # High threshold keeps Black pinned during +5V VSH2 Red drive
    v_th_r: float = 2.2     # Low threshold lets Red move slowly at +5V VSH2

    # Mobilities (capsule-heights / (V * s))
    mu_w: float = 0.34      # White TiO2
    mu_b: float = 0.44      # Black carbon (races ahead of heavy red at +15V)
    mu_r_up: float = 0.115  # Heavy red upward (reaches top in ~0.55s at +15V or ~1.8s at +5V)
    mu_r_dn: float = 0.085  # Heavy red downward (sinks slightly slower than it rises if unshaken)

    # Wall adhesion / baking dynamics
    stick_rate: float = 0.18       # how fast sustained pressing increases wall sticking
    shake_unstick: float = 0.34    # how much each polarity flip loosens wall sticking
    stick_drag: float = 0.58       # max mobility penalty when fully baked (s_stick=1)

    # Ionic double-layer screening
    screen_rate: float = 1.65      # screening buildup per second under DC
    screen_max: float = 0.38       # max fractional field reduction under continuous DC
    screen_relax_tau: float = 0.32 # relaxation time constant (s) during VSS / idle pauses

    # Steric white-cap hindrance on buried red at low voltage
    cap_hindrance: float = 0.65


@dataclass
class PixelState:
    z_w: float = 1.0        # White position [0..1] (1 = viewing top)
    z_b: float = 0.0        # Black position [0..1]
    z_r: float = 0.0        # Red position   [0..1]
    stick: float = 0.0      # Wall adhesion  [0..1] (0 = fresh, 1 = 20s full-baked)
    screen: float = 0.0     # Ionic screening charge [-screen_max .. +screen_max]
    last_sign: int = 0      # Last field sign for AC shake detection
    dc_integral: float = 0.0  # Cumulative V*s for DC balance tracking

    def copy(self) -> "PixelState":
        return PixelState(
            self.z_w, self.z_b, self.z_r, self.stick, self.screen, self.last_sign, self.dc_integral
        )

    @classmethod
    def pure_white(cls) -> "PixelState":
        return cls(z_w=1.0, z_b=0.0, z_r=0.0, stick=0.05)

    @classmethod
    def baked_black(cls) -> "PixelState":
        return cls(z_w=0.0, z_b=1.0, z_r=0.12, stick=0.92)

    @classmethod
    def fresh_black(cls) -> "PixelState":
        return cls(z_w=0.04, z_b=0.95, z_r=0.22, stick=0.18)

    def optics(self) -> dict[str, float]:
        """Compute observable surface white reflectance, black depth, and red chroma [0..1]."""
        # Surface visibility weights concentrate near top layer z in [0.55 .. 1.0]
        def surf(z: float) -> float:
            if z <= 0.50:
                return 0.0
            return ((z - 0.50) / 0.50) ** 1.4

        sw = surf(self.z_w)
        sb = surf(self.z_b)
        sr = surf(self.z_r)
        # Black/Red above White occlude White strongly; Black slightly masks Red unless Red is high
        denom = sw + sb * 1.25 + sr * 1.15 + 1e-6
        white_pct = sw / denom
        black_pct = (sb * 1.25) / denom
        red_pct = (sr * 1.15) / denom
        return {
            "white": white_pct,
            "black": black_pct,
            "red": red_pct,
            "z_w": self.z_w,
            "z_b": self.z_b,
            "z_r": self.z_r,
            "stick": self.stick,
        }


def step_pixel(state: PixelState, v_eff: float, dt: float, p: BWRParams, substeps: int = 8) -> None:
    """Advance pixel physics by dt seconds under effective electric field v_eff (V)."""
    if dt <= 0.0:
        return
    h = dt / max(1, substeps)
    sign = 1 if v_eff > 0.5 else (-1 if v_eff < -0.5 else 0)

    # Polarity reversal shakes loose wall adhesion!
    if sign != 0 and state.last_sign != 0 and sign != state.last_sign:
        state.stick = max(0.0, state.stick - p.shake_unstick)
    if sign != 0:
        state.last_sign = sign

    for _ in range(max(1, substeps)):
        if sign == 0:
            # Idle / VSS: ionic screening relaxes exponentially
            state.screen *= math.exp(-h / p.screen_relax_tau)
            continue

        state.dc_integral += v_eff * h

        # Ionic screening reduces effective field during prolonged same-polarity DC
        target_screen = sign * p.screen_max
        state.screen += (target_screen - state.screen) * (1.0 - math.exp(-p.screen_rate * h))
        v_local = v_eff * (1.0 - abs(state.screen) * (1.0 if state.screen * sign > 0 else -0.4))

        # Mobility factor reduced by wall sticking (until shaken loose)
        mob_scale = 1.0 - p.stick_drag * state.stick

        # 1. White (negative charge: rises for v_local < 0, sinks for v_local > 0)
        if abs(v_local) > p.v_th_w:
            eff_w = -math.copysign(abs(v_local) - p.v_th_w, v_local)
            state.z_w += p.mu_w * mob_scale * eff_w * h

        # 2. Black (strong positive charge, high threshold V_th_b)
        if abs(v_local) > p.v_th_b:
            eff_b = math.copysign(abs(v_local) - p.v_th_b, v_local)
            state.z_b += p.mu_b * mob_scale * eff_b * h

        # 3. Red (weak positive charge, low threshold, heavy/slow, hindered by dense white cap)
        if abs(v_local) > p.v_th_r:
            eff_r = math.copysign(abs(v_local) - p.v_th_r, v_local)
            mu_r = p.mu_r_up if eff_r > 0 else p.mu_r_dn
            # When white sits tightly above red, pushing upward through the white cap is hindered
            hindrance = 1.0
            if eff_r > 0 and state.z_w > state.z_r + 0.15:
                hindrance = 1.0 - p.cap_hindrance * max(0.0, state.z_w - state.z_r)
            state.z_r += mu_r * mob_scale * hindrance * eff_r * h

        # Clamp positions & accumulate wall adhesion when pressed against top/bottom walls
        pressed = False
        if state.z_w > 1.0:
            state.z_w = 1.0
            pressed = True
        elif state.z_w < 0.0:
            state.z_w = 0.0
        if state.z_b > 1.0:
            state.z_b = 1.0
            pressed = True
        elif state.z_b < 0.0:
            state.z_b = 0.0
        if state.z_r > 1.0:
            state.z_r = 1.0
        elif state.z_r < 0.0:
            state.z_r = 0.0

        if pressed and abs(v_local) > 10.0:
            state.stick = min(1.0, state.stick + p.stick_rate * h)


def run_pulses(state: PixelState, pulses: list[tuple[float, float]], p: BWRParams) -> None:
    for v_eff, dt in pulses:
        step_pixel(state, v_eff, dt, p)


def run_lut(state: PixelState, lut: bytes, lut_index: int, p: BWRParams) -> None:
    run_pulses(state, decode_lut_pulses(lut, lut_index), p)


# ---------------------------------------------------------------------------
# Import real driver LUT builders (using lightweight mock machine/framebuf)
# ---------------------------------------------------------------------------

def load_driver_builders():
    for name in ("machine", "framebuf", "utime"):
        if name not in sys.modules:
            mod = ModuleType(name)
            if name == "machine":
                mod.Pin = object
                mod.SPI = object
            sys.modules[name] = mod
    sys.path.insert(0, str(ROOT / "pico" / "lib"))
    import epaper_2in66_b as drv
    return drv


# ---------------------------------------------------------------------------
# Evaluation Suites (Validation, 30-Cycle Stress, Fast Wipe, Red Border)
# ---------------------------------------------------------------------------

def evaluate_bw_preset(
    drv,
    p: BWRParams,
    profile_name: str,
    p1_w: int,
    p1_b: int,
    p2_w: int,
    p2_b: int,
    p_fr: int,
    vcom: int = 0x24,
    cycles: int = 20,
) -> dict[str, float]:
    lut_main = drv.build_partial_lut(profile=profile_name, vcom=vcom)
    lut_p1 = drv.build_polish_lut(white_frames=p1_w, black_frames=p1_b, frame_rate_code=p_fr, vcom=vcom)
    lut_p2 = drv.build_polish_lut(white_frames=p2_w, black_frames=p2_b, frame_rate_code=p_fr, vcom=vcom)

    # 1. Single fresh W -> B (with 2-stage polish)
    s_b = PixelState.pure_white()
    run_lut(s_b, lut_main, 2, p)
    opt_b_raw = s_b.optics()
    step_pixel(s_b, 0.0, 0.40, p)
    run_lut(s_b, lut_p1, 2, p)
    step_pixel(s_b, 0.0, 0.65, p)
    run_lut(s_b, lut_p2, 2, p)
    opt_b_pol = s_b.optics()

    # 2. Single fresh B -> W (erasing that polished black!)
    s_w = s_b.copy()
    run_lut(s_w, lut_main, 1, p)
    opt_w_raw = s_w.optics()
    step_pixel(s_w, 0.0, 0.40, p)
    run_lut(s_w, lut_p1, 1, p)
    step_pixel(s_w, 0.0, 0.65, p)
    run_lut(s_w, lut_p2, 1, p)
    opt_w_pol = s_w.optics()

    # 3. Multi-cycle torture test: alternating W -> B -> W -> B ... (checks red creep!)
    s_cyc = PixelState.pure_white()
    worst_red = 0.0
    worst_w = 1.0
    for _ in range(cycles):
        run_lut(s_cyc, lut_main, 2, p)
        step_pixel(s_cyc, 0.0, 0.40, p)
        run_lut(s_cyc, lut_p1, 2, p)
        worst_red = max(worst_red, s_cyc.optics()["red"])
        run_lut(s_cyc, lut_main, 1, p)
        step_pixel(s_cyc, 0.0, 0.40, p)
        run_lut(s_cyc, lut_p1, 1, p)
        step_pixel(s_cyc, 0.0, 0.65, p)
        run_lut(s_cyc, lut_p2, 1, p)
        worst_w = min(worst_w, s_cyc.optics()["white"])

    # 4. Stationary black text torture: 20 partial updates on neighboring pixels (LUT0)
    s_stat = s_b.copy()
    for _ in range(cycles):
        run_lut(s_stat, lut_main, 0, p)
    stat_red = s_stat.optics()["red"]

    return {
        "ms_main": lut_total_ms(lut_main),
        "ms_p1": lut_total_ms(lut_p1),
        "ms_p2": lut_total_ms(lut_p2),
        "b_raw": opt_b_raw["black"],
        "b_pol": opt_b_pol["black"],
        "b_red": opt_b_pol["red"],
        "w_raw": opt_w_raw["white"],
        "w_pol": opt_w_pol["white"],
        "cyc_worst_red": worst_red,
        "cyc_worst_w": worst_w,
        "stat_red": stat_red,
    }


def evaluate_border_red(p: BWRParams, vsh1=0x41, vsh2=0xB0, vsl=0x32, vcom=0x24) -> None:
    """Compare Direct White->Red (+5V) vs Black-First->Short Drop->Red (+5V)."""
    vp = decode_vsh1(vsh1) - decode_vcom(vcom)
    vr = decode_vsh2(vsh2) - decode_vcom(vcom)
    vn = decode_vsl(vsl) - decode_vcom(vcom)

    # Method A (old): White reset (0.58s) -> Direct VSH2 +5V (1.5s)
    sa = PixelState.pure_white()
    run_pulses(sa, [(vn, 0.58), (vr, 1.50)], p)
    oa = sa.optics()

    # Method B (user's insight: Black first -> brief Black-drop -> VSH2 Red!)
    sb = PixelState.pure_white()
    run_pulses(sb, [(vn, 0.30), (vp, 0.55), (vn, 0.22), (vr, 1.15)], p)
    ob = sb.optics()

    # Method C (2-cycle Black-prelift + VSH2 Red, ~2.5s)
    sc = PixelState.pure_white()
    run_pulses(sc, [(vn, 0.25), (vp, 0.45), (vn, 0.20), (vp, 0.45), (vn, 0.24), (vr, 1.10)], p)
    oc = sc.optics()

    print("\n=== Red Border / Red Pixel Drive Physics Comparison ===")
    print(f"  A) Old Direct W->Red  (2.08s): red={oa['red']*100:5.1f}%  black={oa['black']*100:4.1f}%  white={oa['white']*100:4.1f}%  (z_r={oa['z_r']:.2f})")
    print(f"  B) Black->Drop->Red   (2.22s): red={ob['red']*100:5.1f}%  black={ob['black']*100:4.1f}%  white={ob['white']*100:4.1f}%  (z_r={ob['z_r']:.2f})")
    print(f"  C) 2x PreLift->Red    (2.69s): red={oc['red']*100:5.1f}%  black={oc['black']*100:4.1f}%  white={oc['white']*100:4.1f}%  (z_r={oc['z_r']:.2f})")


def evaluate_fast_wipe(drv, p: BWRParams, vcom: int = 0x24) -> None:
    """Compare old Black-first wipe vs White-first 3-blink wipe on a red-crept black pixel."""
    # Worst-case starting pixel: previously heavily used black with red already elevated!
    dirty_blk = PixelState(z_w=0.05, z_b=0.95, z_r=0.55, stick=0.55)
    dirty_wht = PixelState(z_w=0.82, z_b=0.22, z_r=0.35, stick=0.40)

    def sim_wipe(seq_luts: list[tuple[bytes, int]], name: str) -> None:
        sb = dirty_blk.copy()
        sw = dirty_wht.copy()
        total_ms = 0.0
        for lut, idx in seq_luts:
            total_ms += lut_total_ms(lut)
            run_lut(sb, lut, idx, p)
            run_lut(sw, lut, idx, p)
        # Then draw NEW black on top of the wiped formerly-black pixel to check if red pops back!
        fresh_lut = drv.build_partial_lut(profile="snap", vcom=vcom)
        sb_reblack = sb.copy()
        run_lut(sb_reblack, fresh_lut, 2, p)
        ob = sb.optics()
        ow = sw.optics()
        orb = sb_reblack.optics()
        print(
            f"  {name:24s} ({total_ms/1000:.2f}s): "
            f"wiped_W={ob['white']*100:5.1f}% (z_r={ob['z_r']:.2f}, stick={ob['stick']:.2f}) | "
            f"re-black red={orb['red']*100:4.1f}% blk={orb['black']*100:5.1f}% | "
            f"prev_W->W={ow['white']*100:5.1f}%"
        )

    w_bl = drv.build_polish_lut(white_frames=26, black_frames=0, frame_rate_code=0x4, vcom=vcom)
    b_bl = drv.build_polish_lut(white_frames=0, black_frames=16, frame_rate_code=0x4, vcom=vcom)
    b_old = drv.build_polish_lut(white_frames=0, black_frames=28, frame_rate_code=0x4, vcom=vcom)
    deep_38 = drv.build_partial_lut(profile="deep", white_frames=38, keep_white=4, vcom=vcom)
    deep_50 = drv.build_partial_lut(profile="deep", white_frames=50, keep_white=5, vcom=vcom)
    w_shk = drv.build_partial_lut(profile="fast", shake_frames=5, shake_pairs=2, reset_frames=0, white_frames=28, black_frames=0, finish_black=0, keep_black=0, keep_white=3, vcom=vcom)
    b_short = drv.build_polish_lut(white_frames=0, black_frames=12, frame_rate_code=0x4, vcom=vcom)

    print("\n=== Fast Reset Wipe Physics Comparison (starting from red-crept black!) ===")
    sim_wipe([(b_old, 2), (deep_50, 1)], "Old Black-First (2.2s)")
    sim_wipe([(w_bl, 1), (b_bl, 2), (w_bl, 1), (b_bl, 2), (w_bl, 1), (b_bl, 2), (deep_38, 1)], "Cur 3-Blink (3.6s)")
    sim_wipe([(w_shk, 1), (b_short, 2), (w_shk, 1), (b_short, 2), (deep_50, 1)], "Opt 2-ShakeBlink (3.5s)")
    sim_wipe([(w_shk, 1), (b_short, 2), (w_shk, 1), (b_short, 2), (w_shk, 1), (b_short, 2), (deep_50, 1)], "Opt 3-ShakeBlink (4.3s)")


def optimize_waveforms(drv, p: BWRParams, vcom: int = 0x24) -> None:
    """Grid-search Pareto-optimal active B/W partial LUTs under strict red/ghost bounds."""
    print("\n=== Physics Optimizer: Searching Optimal Active Partial LUTs (FR6 / FR7) ===")
    best_turbo = None
    best_ultra = None

    for fr in (0x6, 0x7):
        for sh_f, sh_p in ((0, 0), (2, 1), (3, 1)):
            for rst in (0, 3, 5, 7):
                for wf in range(14, 29, 2):
                    for bf in range(12, 23, 2):
                        for fin in (3, 5, 7):
                            lut = drv.build_partial_lut(
                                shake_frames=sh_f, shake_pairs=sh_p, reset_frames=rst,
                                white_frames=wf, black_frames=bf, finish_black=fin,
                                keep_black=1 if fr == 0x6 else 0, keep_white=3 if fr == 0x6 else 2,
                                frame_rate_code=fr, vcom=vcom,
                            )
                            ms = lut_total_ms(lut)
                            # Evaluate with 2-stage white-safe polish
                            p1 = drv.build_polish_lut(white_frames=14, black_frames=4, frame_rate_code=fr, vcom=vcom)
                            p2 = drv.build_polish_lut(white_frames=14, black_frames=0, frame_rate_code=fr, vcom=vcom)

                            s = PixelState.pure_white()
                            worst_red = 0.0
                            worst_w = 1.0
                            min_b = 1.0
                            for _ in range(15):
                                run_lut(s, lut, 2, p)
                                ob_raw = s.optics()
                                min_b = min(min_b, ob_raw["black"])
                                step_pixel(s, 0.0, 0.40, p)
                                run_lut(s, p1, 2, p)
                                worst_red = max(worst_red, s.optics()["red"])
                                run_lut(s, lut, 1, p)
                                step_pixel(s, 0.0, 0.40, p)
                                run_lut(s, p1, 1, p)
                                step_pixel(s, 0.0, 0.65, p)
                                run_lut(s, p2, 1, p)
                                worst_w = min(worst_w, s.optics()["white"])

                            cand = (ms, fr, sh_f, sh_p, rst, wf, bf, fin, min_b, worst_w, worst_red)
                            # Turbo target: clean zero-red (red < 2%), crisp black (>= 88%), bright white (>= 97%)
                            if worst_red < 0.02 and min_b >= 0.88 and worst_w >= 0.97:
                                if best_turbo is None or ms < best_turbo[0]:
                                    best_turbo = cand
                            # Ultra target: absolute fastest readable A2 (< 220ms, black >= 75%, white >= 93%, red < 5%)
                            if ms <= 220.0 and worst_red < 0.05 and min_b >= 0.75 and worst_w >= 0.93:
                                if best_ultra is None or ms < best_ultra[0]:
                                    best_ultra = cand

    for label, c in (("Best Zero-Red Turbo", best_turbo), ("Best Max-Speed Ultra", best_ultra)):
        if c is None:
            print(f"  {label}: no candidate matched constraints")
        else:
            ms, fr, sh_f, sh_p, rst, wf, bf, fin, min_b, worst_w, worst_red = c
            print(
                f"  {label}: {ms:.0f} ms @ FR{fr} "
                f"(sh={sh_f}x{sh_p}, rst={rst}, w={wf}, b={bf}, fin={fin}) -> "
                f"raw_B={min_b*100:.1f}%, 15cyc_W={worst_w*100:.1f}%, 15cyc_Red={worst_red*100:.2f}%"
            )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--optimize", action="store_true", help="run grid-search waveform optimizer")
    parser.add_argument("--vcom", type=lambda s: int(s, 0), default=0x24, help="VCOM register (default: 0x24)")
    args = parser.parse_args()

    drv = load_driver_builders()
    p = BWRParams()

    print("=== Current Driver SPEED_PRESETS Physics Simulation (20-Cycle Torture Test) ===")
    print(f"{'Preset':10s} {'Main':>6s} {'P1':>5s} {'P2':>5s} | {'B_raw':>6s} {'B_pol':>6s} {'Red1':>5s} | {'W_raw':>6s} {'W_pol':>6s} | {'20cRed':>6s} {'20cW':>6s} {'StatR':>6s}")
    print("-" * 92)
    for name, (prof, p1w, p1b, p2w, p2b, pfr) in drv.SPEED_PRESETS.items():
        r = evaluate_bw_preset(drv, p, prof, p1w, p1b, p2w, p2b, pfr, vcom=args.vcom)
        print(
            f"{name:10s} {r['ms_main']:5.0f}m {r['ms_p1']:4.0f}m {r['ms_p2']:4.0f}m | "
            f"{r['b_raw']*100:5.1f}% {r['b_pol']*100:5.1f}% {r['b_red']*100:4.1f}% | "
            f"{r['w_raw']*100:5.1f}% {r['w_pol']*100:5.1f}% | "
            f"{r['cyc_worst_red']*100:5.1f}% {r['cyc_worst_w']*100:5.1f}% {r['stat_red']*100:5.1f}%"
        )

    evaluate_fast_wipe(drv, p, vcom=args.vcom)
    evaluate_border_red(p, vcom=args.vcom)

    if args.optimize:
        optimize_waveforms(drv, p, vcom=args.vcom)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
