# BLE RSSI による在室・退出判定（試作）

M5StickCを携帯型BLEビーコン、Raspberry Pi Pico 2 Wを固定式受信機として使用し、受信信号強度（RSSI）から教室への在室・退出を推定します。

この試作はWi-Fi、電子ペーパー、Cloudflare Workerとの接続を必要としません。既存の `pico/main.py` は変更せず、別ファイルとして動かします。Web・電子ペーパーとの連携は今後の課題です。

## 使用機器・ソフトウェア

- M5StickC（ESP32搭載、初代を想定）、USBデータケーブル、Arduino IDE 2.x
- Arduino IDEのM5Stackボードパッケージ（ESP32 BLEライブラリを含む）、M5Unified、M5GFX
- Raspberry Pi Pico 2 W、USBデータケーブル、Pico 2 W対応MicroPython、Thonny
- BLEのペアリングや追加通信モジュールは不要

## 送信器の導入

1. [Arduino IDE](https://www.arduino.cc/en/software) をインストールします。
2. Arduino IDEの「ファイル → 基本設定 → 追加のボードマネージャのURL」に次を追加します。

   ```text
   https://static-cdn.m5stack.com/resource/arduino/package_m5stack_index.json
   ```

3. ボードマネージャでM5Stackをインストールし、実際のM5StickCのボードを選択します。
4. ライブラリマネージャでM5UnifiedとM5GFX（依存ライブラリを含む）をインストールします。
5. [ble_beacon.ino](../m5stickc/ble_beacon/ble_beacon.ino) をArduino IDEで開き、USBポートを選択して書き込みます。
6. 画面に `M5_BEACON_01` と `TRANSMITTING` が表示されることを確認します。

既定のAdvertising方式は接続不要の非接続型で、設定間隔は200 ms（320 × 0.625 ms）です。BLE規格上のランダム遅延やパケット欠落により、個々の受信間隔は一定ではありません。初代StickCを想定しており、コンパイル・実機動作は利用するボードパッケージで確認してください。

## 受信器の導入

1. [Pico 2 W用MicroPythonファームウェア](https://micropython.org/download/RPI_PICO2_W/) を導入し、ThonnyでPico 2 Wを選択します。
2. Shellで `import bluetooth` が成功することを確認します。
3. [ble_receiver.py](../pico/ble_receiver.py) をThonnyで開き、Picoへ保存する場合は `ble_receiver.py` の名前で保存します（既存の `main.py` を上書きしない）。
4. 実行前に既存のプログラムが動いている場合は停止し、F5でBLE測定用スクリプトを実行します。
5. メニューの「表示（View）→ プロッター（Plotter）」を有効にします。
6. M5StickCを近づけたり遠ざけたりし、Shellとグラフを確認します。停止はThonnyの停止ボタンまたはCtrl+Cです。

グラフには実測RSSI、直近10点の移動平均、上下限（0、-100 dBm）、退出判定基準（-92 dBm）を出力します。定数の表示はPlotterの自動スケールを利用した擬似的な固定範囲で、範囲外の値が出れば拡張されることがあります。

## 判定条件

| パラメータ | 既定値 | 意味 |
| --- | ---: | --- |
| TARGET_NAME | M5_BEACON_01 | 発信器の識別名 |
| N | 10 | 移動平均の点数 |
| THRESHOLD | -92 dBm | 教室内の実測最小値に基づく暫定値。等号を含めて弱いと判定 |
| EXIT_TIME | 15000 ms | 弱いRSSIが継続した場合の退出確定時間 |
| MAX_RX_GAP | 3000 ms | 受信が途切れた場合に弱信号タイマーをリセットする暫定値 |

- RSSIが-92 dBmより強い場合は在室と判断し、退出判定タイマーをリセットします。
- RSSIが-92 dBm以下の場合は時刻を記録し、受信間隔が3秒以下の測定を続けながら15秒以上弱い値が観測された場合のみ退出扱いにします。
- 退出判定中は直前の確定状態を維持し、起動直後に弱い信号のみが届く場合は確定まで所在不明です。
- 明示的な状態変更メッセージは遷移時だけ表示します。移動平均はグラフ用で、退出判定にはRSSI実測値を使用します。
- 受信途絶だけでは退出と判定しません。最後の確定状態が古くなる可能性があるため、タイムアウトによる「所在不明」表示は別途実装・評価します。

## 確認項目

| 操作 | 期待結果 |
| --- | --- |
| 近距離で-92 dBmより強い信号を受信 | 在室表示 |
| -92 dBm以下を15秒未満観測して回復 | 退出しない、判定解除 |
| -92 dBm以下を15秒以上連続観測 | 退出を表示 |
| 退出後に-92 dBmより強い信号を受信 | 在室を表示 |
| 弱信号の途中で3秒を超えて受信が途絶 | 次の受信でタイマーをリセット |
| Thonny Plotterを有効化 | RSSI・移動平均・判定基準線・上下限を表示 |

判定ロジックとAdvertisingデータ解析はPC上のPythonでもテストできます。

```sh
python -m unittest discover -s tests -v
```

実機では壁、人体、端末の向き、受信間隔などの影響を測定し、判定精度を評価してください。教室内でも-92 dBmが観測されているため、しきい値は実験結果に応じて調整が必要です。電波強度から先生の所在を確実に特定できるわけではありません。実運用では本人の同意を得て、必要な所在情報だけを扱ってください。

## 参考資料

- [M5StickC Arduino開発ガイド](https://docs.m5stack.com/ja/arduino/m5stickc/program)
- [M5Stackボードマネージャ](https://docs.m5stack.com/en/arduino/arduino_board)
- [MicroPython Bluetooth API](https://docs.micropython.org/en/latest/library/bluetooth.html)
- [MicroPython time API](https://docs.micropython.org/en/latest/library/time.html)
- [Thonny Shell / Plotter](https://github.com/thonny/thonny/blob/master/thonny/plugins/help/shell.rst)
