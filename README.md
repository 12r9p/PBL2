# Pico e-Paper Cloud

Raspberry Pi Pico 2 W と Waveshare Pico-ePaper-2.66-B を横向きで使い、Cloudflare Worker とスマートフォンのQR読み取りでペアリングするプロジェクトです。

## Picoへ転送して起動する

Pico 2 Wは2.4GHz Wi-Fiを使います。5GHz専用SSIDでは接続できません。

1. PicoをBOOTSELモードにして、[MicroPython Pico 2 W firmware](https://micropython.org/download/RPI_PICO2_W/) のUF2を `RP2350` ドライブへコピーします。
2. Wi-Fi設定をローカルファイルへ用意します。

   ```sh
   cp pico/.env.example pico/.env
   ```

   `pico/.env` を開き、`WIFI_SSID` と `WIFI_PASSWORD` を入力してください。このファイルとPico上に作る `config.py` はGit管理対象外です。認証情報をチャットやGitHubへ貼らないでください。

3. 転送ツールを一度だけインストールして、PicoをUSB接続します。

   ```sh
   python3 -m venv .venv
   .venv/bin/pip install mpremote
   python3 scripts/copy_to_pico.py
   ```

   スクリプトはPythonコード、ディスプレイドライバ、QRライブラリ、TLS証明書を転送し、`.env` から一時的に `config.py` を生成してPicoへコピーします。通常セットアップではPicoに保存されたペアリング情報 `device_token.txt` も削除して再起動します。Wi-Fiの値を端末へ表示したり、リポジトリ内へ生成したりしません。

   HTTPS用CA証明書はGoogle Trust Servicesの公式リポジトリにあるGTS Root R4を使います。転送前に `curl -A 'OpenAI File Downloader, XaiImageApiFetch/1.0' https://pki.goog/repo/certs/gtsr4.pem -o pico/ca.pem` で取得してください。この公開証明書はGit管理から除外しています。

4. Wi-Fi接続後、PicoはWorkerへアクセスして端末用トークンを作り、画面にペアリングQRを表示します。トークンはPicoの `device_token.txt` に保存され、次回起動でも使われます。スマートフォンでQRを読み取るとブラウザが開き、その端末が登録されます。同じブラウザで複数のPicoを登録でき、端末選択メニューから個別に操作できます。QRは10分で期限切れになるため、必要ならCENTERボタンで更新してください。

通常セットアップを再実行すると保存済みのペアリング情報が消去され、新しい端末トークンとQRが発行されます。新しいQRを読み取るとブラウザ側の保存トークンも更新されます。コードだけ転送してペアリングを維持する場合は `python3 scripts/copy_to_pico.py --code-only` を使ってください。Wi-Fi設定前の画面には設定手順が表示されます。

### 画面とスイッチ

画面は296×152の横向きです。e-Paper基板はPicoへ直接装着する想定です。別配線の場合:

| e-Paper | Pico 2 W |
|---|---|
| VCC | VSYS |
| GND | GND |
| DIN | GP11 |
| CLK | GP10 |
| CS | GP9 |
| DC | GP8 |
| RST | GP12 |
| BUSY | GP13 |

5方向スイッチ基板の独立出力 `UP / DOWN / LEFT / RIGHT / CENTER` は、各GPIOとGNDへ接続します。入力は内部プルアップです。

| スイッチ出力 | GPIO | Pico物理ピン |
|---|---:|---:|
| UP | GP14 | 19 |
| DOWN | GP15 | 20 |
| LEFT | GP16 | 21 |
| RIGHT | GP17 | 22 |
| CENTER | GP18 | 24 |

ペアリング後は5秒ごとにWorkerから対象端末向けのメッセージを確認し、新しいメッセージがあれば画面へ表示します。BOOTSELまたはCENTERを押すと、次の定期確認を待たずに取得します。画面へ反映した確認もWorkerへ返します。5方向入力のテレメトリは実験用として10秒間隔で送信します。通常運用へ戻す場合は `pico/main.py` の `TELEMETRY_INTERVAL_MS` を `60000` に変更してください。Web画面には端末ごとの最終ポーリングからの経過時間とメッセージの画面反映状況を表示します。X/Yアナログ出力と押し込みスイッチのジョイスティックの場合は、X→GP26、Y→GP27、SW→GP18に配線して入力コードを変更してください。GPIOには0〜3.3Vを入力します。

ペアリング済みの端末では画面にメニューが表示されます。UP/DOWNで項目を選び、CENTERで「Get message」「Device status」「Return to home」を実行します。「Refresh mode」を選んでCENTERを押すと、QualityとFASTを切り替えられます。FASTは赤色を使わず、画面全体を黒白の部分更新波形で描画します。赤色を含むQRや画像メッセージは通常の全画面更新に自動で切り替わります。残像を抑えるため、部分更新を5回行うと通常波形で全画面更新します。メニュー操作や画面のきれいさを優先する場合はQuality、単色画面の書き換え速度を優先する場合はFASTを使ってください。モードは起動時にQualityへ戻ります。

## Local debugging (Worker, browser, Pico, USB serial)

The local debug Worker uses a separate local D1 database in `.wrangler/local-debug`; it never binds the production D1 database. Keep the computer and Pico on the same private Wi-Fi network.

1. Start the local Worker in Terminal 1:

   ```sh
   python3 scripts/start_local_debug.py
   ```

   The script applies migrations to the local D1 database, then prints both the browser URL and the LAN URL. Use the printed LAN URL on a phone for QR pairing and message entry.

2. To point the connected Pico at this local Worker, run in Terminal 2:

   ```sh
   python3 scripts/copy_to_pico.py --local-debug
   ```

   This reads Wi-Fi credentials from `pico/.env`, sets the local Worker address automatically, and resets only the local pairing token. It leaves the production pairing token on the Pico untouched. The explicit local-debug mode permits plain HTTP only to private IPv4 addresses and stores its token in `device_token.local.txt`. Do not use it on a public/shared Wi-Fi network.

3. Watch Pico logs from Terminal 3 without sending REPL commands or interrupting the program:

   ```sh
   .venv/bin/python scripts/watch_pico_serial.py
   ```

To switch the Pico back to production while keeping its saved production pairing, run `python3 scripts/copy_to_pico.py --keep-pairing`. Run `python3 scripts/copy_to_pico.py` without the option if you want to reset production pairing and get a fresh QR. To leave the device unchanged, keep it on its current configuration and use only the local browser preview.

## Independent Python simulator project

The standalone Python simulator lives in `simulator/` and does not import the Pico firmware project. Start it from the repository root with `python3 simulator/server.py`, then open [http://localhost:8765](http://localhost:8765). Import your Pico `.py` entry file and any local Python modules, press Run, and use the virtual five-way switch or BOOTSEL while the source is running. The simulator uses local sample Wi-Fi, pairing, and message data and does not contact the Worker or physical hardware. See `simulator/README.md` for its supported MicroPython shims and limitations.

## Cloudflare Worker

Node.js/npmが必要です。ローカルWorkerは次のコマンドで起動します。

```sh
npm install
npx wrangler d1 migrations apply pico-epaper-db --local
npm run dev
```

標準のローカル確認: http://localhost:8787/ （疎通確認API: `/api/health`）。WorkerはD1に端末・ペアリング情報を保存し、端末トークンとスマートフォンの制御トークンのハッシュだけを保存します。QRのペアリングコードは一度だけ使えます。Pico実機も含むデバッグには上の `scripts/start_local_debug.py` を使ってください。

本番Worker: [https://pbl.s-t.work](https://pbl.s-t.work)。D1スキーマ更新後にWorkerをデプロイします。

```sh
npx wrangler d1 migrations apply pico-epaper-db --remote
npm run deploy
```

## GitHub

ソースは[Private GitHubリポジトリ](https://github.com/12r9p/pico-epaper-cloud)で管理します。`pico/.env`、`pico/config.py`、`pico/device_token.txt`、`pico/ca.pem` はリポジトリへ追加しないでください。

## 参考

- [Waveshare Pico-ePaper-2.66-B](https://www.waveshare.com/wiki/Pico-ePaper-2.66-B)
- [Waveshare MicroPython driver](https://github.com/waveshareteam/Pico_ePaper_Code)
- [uQR MicroPython library](https://github.com/JASchilz/uQR)
- [Raspberry Pi Pico 2 W firmware](https://micropython.org/download/RPI_PICO2_W/)
