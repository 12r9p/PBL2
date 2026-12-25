# Pico e-Paper Cloud

Raspberry Pi Pico 2 W と Waveshare Pico-ePaper-2.66 を動作確認し、Cloudflare Worker 経由で端末の状態と表示メッセージをやりとりするプロジェクトです。

## いま接続されている機器

USB上で `RP2350` と表示され、`INFO_UF2.TXT` は `Model: Raspberry Pi RP2350` でした。Pico 2 WのBOOTSELドライブへMicroPython 1.29.0を書き込み、`/dev/cu.usbmodem3101` でUSBシリアルを確認しました。

Pico 2 WのWi-Fiは2.4GHz帯です。5GHz専用SSIDでは接続できません。

## 配線

赤いノイズが出たため、接続中の画面を赤・黒・白の三色版「Pico-ePaper-2.66-B」として扱い、三色用ドライバに切り替えました。公式資料では同じ2.66インチに白黒版と赤黒白版があります。基板裏面の型番に `-B` があるか確認してください。[三色版](https://www.waveshare.com/wiki/Pico-ePaper-2.66-B) [白黒版](https://www.waveshare.com/wiki/Pico-ePaper-2.66)

e-Paper基板はPicoへ直接装着する想定です。別配線にする場合:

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

### 5ポジションスイッチ

一般的な5方向スイッチ基板の `UP / DOWN / LEFT / RIGHT / CENTER` 出力を使います。各出力を次へ接続し、スイッチ基板の `GND` をPicoのGNDへ接続してください。コード側で内部プルアップを使います。

| スイッチ出力 | GPIO | Pico物理ピン |
|---|---:|---:|
| UP | GP14 | 19 |
| DOWN | GP15 | 20 |
| LEFT | GP16 | 21 |
| RIGHT | GP17 | 22 |
| CENTER | GP18 | 24 |

GP14〜18はe-Paper配線と重ならない空きGPIOです。スイッチ基板によっては5つの独立出力ではなく、X/Yアナログ出力と押し込みスイッチのものがあります。その場合はX→GP26（物理31）、Y→GP27（物理32）、SW→GP18に変更し、`pico/main.py` の入力方式を変更してください。GPIOへ5Vを入力しないでください。アナログ電圧も0〜3.3Vの範囲にしてください。

この表示器とWi-Fiを使う構成で、他に空いているGPIOはGP0〜7、GP19〜22、GP26〜28です。GP23〜25とGP29はPico 2 W内部の電源・無線関連に使われるため使いません。

## Picoの準備

1. PicoをBOOTSELモードにします（BOOTSELを押しながらUSBを接続）。
2. [MicroPython Pico 2 W firmware](https://micropython.org/download/RPI_PICO2_W/) の UF2 を `RP2350` ドライブへコピーします。コピー後にドライブが消えて再起動します。
3. `pico/config.py.example` を `pico/config.py` にコピーしてWi-Fi SSID/パスワードを入力します。設定ファイルはGit管理対象外です。
4. `python3 -m venv .venv && .venv/bin/pip install mpremote` でUSBシリアル転送ツールを準備します。
5. `.venv/bin/mpremote connect auto fs cp pico/lib/epaper_2in66_b.py :epaper_2in66_b.py` と `.venv/bin/mpremote connect auto fs cp pico/main.py :main.py` を実行します。Wi-Fi設定ファイルを作成した場合は `:config.py`、HTTPS用の信頼CA証明書を `pico/ca.pem` に用意した場合は `:ca.pem` にもコピーします。起動時に自動実行されます。
6. 初回は画面の白黒チェック、起動表示、ボタン読み取り、Wi-Fi接続状況を表示します。USBシリアルログは `mpremote connect auto` で確認できます。

HTTPS用CA証明書はGoogle Trust Servicesの公式リポジトリにあるGTS Root R4を使います。`curl -A 'OpenAI File Downloader, XaiImageApiFetch/1.0' https://pki.goog/repo/certs/gtsr4.pem -o pico/ca.pem` で取得してください。この公開証明書はGit管理から除外しています。

Worker連携ではWi-Fi SSID/パスワードと `DEVICE_TOKEN` を `pico/config.py` に設定します。SSID/パスワードはこの例では空欄です。

## BLEによる在室・退出判定（試作）

M5StickCからBLE信号を送信し、Pico 2 WでRSSIを測定する独立した試作用コードです。セットアップ・判定条件・Thonny Plotterでの確認手順は [BLE在室判定ガイド](docs/ble_presence.md) を参照してください。既存の電子ペーパー・Worker用 `pico/main.py` はそのまま使用できます。

## Cloudflare Worker

Node.js/npmが必要です。

```sh
npm install
npx wrangler d1 migrations apply pico-epaper-db --local
cp .dev.vars.example .dev.vars
npm run dev
```

`.dev.vars` にランダムなローカル用トークンを設定してください。Picoの `DEVICE_TOKEN` とブラウザ画面の入力欄にも同じ値を設定します（`.dev.vars` はGit除外済み）。

ローカル確認URL: http://localhost:8787/ （API: `/api/health`）。ローカル画面はWorkerの疎通確認用です。

本番WorkerはSatoTakumiのCloudflareアカウントにデプロイ済みです: https://pbl.s-t.work （health: `/api/health`）。D1 `pico-epaper-db` と `0001_init.sql` も適用済みです。

### Picoとの接続

1. `pico/config.py.example` を `pico/config.py` にコピーします。
2. `WIFI_SSID` と `WIFI_PASSWORD` に2.4GHz Wi-Fiの情報を記入します。
3. 自分で長いランダム値を決め、`DEVICE_TOKEN` に記入します。ソース管理・チャットには貼らないでください。
4. リポジトリ直下で `npx wrangler secret put DEVICE_TOKEN` を実行し、同じ値をCloudflareに保存します。WorkerのAPIはこの設定後に利用できます。
5. Worker URLと設定済みの `config.py`、ドライバ、`main.py`、`ca.pem` をPicoへ転送します。時計合わせ後、CENTERでWorkerのメッセージを読み、Web画面から送ったメッセージを表示します。端末は1分ごとにテレメトリを送信します。
6. ブラウザで https://pbl.s-t.work を開き、同じトークンを入力して保存します。メッセージ送信と最新テレメトリ表示が使えます。

トークンはCloudflare Worker secret、`pico/config.py`、ブラウザのローカルストレージにのみ設定し、GitHubへpushしないでください。Wi-Fi情報も同様です。

端末は `/api/device/telemetry` に状態を送り、`/api/device/message` から画面メッセージを受け取ります。Workerの `/api/control/message` は認証済みリクエストのみ受け付けます。端末側HTTPS通信はCA証明書検証を必須にしています。WorkerのTLS証明書チェーンを発行した信頼ルートCAのPEMを `pico/ca.pem` として端末へ転送してください。Wi-Fi接続後にNTPで時計を合わせてから通信します。

## GitHub

ソースはGitHubのPrivateリポジトリで管理します: https://github.com/12r9p/pico-epaper-cloud

## 参照

- [Waveshare Pico-ePaper-2.66 wiki](https://www.waveshare.com/wiki/Pico-ePaper-2.66)
- [Waveshare MicroPython driver](https://github.com/waveshareteam/Pico_ePaper_Code)
- [Raspberry Pi Pico 2 W datasheet](https://datasheets.raspberrypi.com/picow/pico-2-w-datasheet.pdf)
- [MicroPython Pico 2 W firmware](https://micropython.org/download/RPI_PICO2_W/)
