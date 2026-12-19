# SAIG 08 · 遮面与包裹提示工作台

[SQLite 数据库版启动与数据说明](DATABASE.md)

在操作者明确开启的值班时段内，对静态图片中的可见遮挡与包裹携带情况给出人工复核提示。默认关闭，重新启动后需再次开启。

## 在本机运行

使用 64 位 Python 3.12，推荐在独立虚拟环境中执行。程序在 CPU 上进行推理，通过浏览器访问本机服务。

```shell
python -m pip install -r requirements.txt
python run.py
```

按终端打印的地址打开页面，默认使用 `127.0.0.1:8008`。按 Ctrl+C 停止服务。仓库仅提供源码与构建说明，不含案例图片、运行环境或权重。未配置模型时可以打开页面，分析功能需等所有必需文件通过校验后使用。程序不会联网获取模型。

## 准备模型

在仓库根目录创建 `weights/`。按照[模型文件与校验值](licenses/weights-provenance.json)所列固定版本准备本地文件，完成后重启服务。第三方许可文本见 [licenses](licenses/)。

1. [YOLOX-S](https://huggingface.co/opencv/object_detection_yolox/tree/78c368f74ce73ee28fc7a1be418a598c71b58b52) 的 `object_detection_yolox_2022nov.onnx` 改名为 `yolox_s.onnx`。
2. 从 [RTMPose-m](https://huggingface.co/Tau-J/RTMPose/tree/cd4d7095f5cfc9cfc4f46289bee91ea4a1e1d9fd/rtmposev1/onnx_sdk) 的 `rtmpose-m_simcc-body7_pt-body7_420e-256x192-e48f03d0_20230504.zip` 取出 `end2end.onnx`，改名为 `rtmpose-m.onnx`。
3. 将 [SigLIP 2](https://huggingface.co/onnx-community/siglip2-base-patch16-224-ONNX/tree/dedd1e35000301332db9d8d769b3c0f9d5af72ad) 的 `onnx/vision_model_quantized.onnx` 改名为 `siglip2.onnx`。另将同版 `onnx/text_model_quantized.onnx` 和 `tokenizer.model` 直接置于根目录下的 `text-assets/`，用于生成文本向量。
4. 从 [Grounding DINO Tiny](https://huggingface.co/mtbui2010/grounding-dino-tiny-fixedmask-ONNX/tree/982ee3f092cf35b0ed4c1251e1e0f4121909edf4) 获取 `model-fixedmask.onnx` 和 `vocab.txt`，原名放入 `weights/`。

在根目录执行以下命令，一次性生成文本向量与提示词。构建过程无需任何用户图片。校验清单见 [weights.lock.json](weights.lock.json)。

```shell
python -m pip install sentencepiece==0.2.3
python tests/build_text.py text-assets
```

## 使用与隐私

选择本机图片或同场景有序图组，确认素材来源。图组需附 UTF-8 CSV，含带时区的采集时间及点位。模拟时钟使用 `simulated` 标识。设置有效时段并手动开启提示后，点击开始分析。遮挡、背光和画面模糊都可能导致判断失误。

仅使用已获许可的非监控静态图片。禁止导入真实监控画面、视频及截帧。所有提示均须人工核实，不用于身份识别、自动报警或处置。请勿根据提示推断个人意图或健康状况。

图像副本和复核记录保存在本机 `private/`，数据库未另行加密。请使用受保护的本地目录，避免云同步。导出文件和历史记录按授权期限单独清理，勿提交到版本库。

## 开源许可

本项目原创代码采用 [MIT 许可证](LICENSE)。第三方组件、模型和素材遵循各自许可。

## 本机数据库检查

启动后自动创建 `private/desk08.sqlite3`。准备好上述运行环境后，在仓库根目录运行 `python check_database.py`，用临时库检查业务读写和 SQLite 完整性。测试不会写入正式数据目录。
