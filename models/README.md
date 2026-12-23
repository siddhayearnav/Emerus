# Models folder

Emerus reads local model files from here. They are downloaded once by `scripts\setup.ps1 -DownloadModels`, and never at runtime.

- `whisper\ggml-base.en.bin`: speech recognition (whisper.cpp). Other ggml models work too; set `whisper_model_file` to match.
- `piper\en_US-joe-medium.onnx` and `en_US-joe-medium.onnx.json`: the spoken voice (Piper).
- `kokoro\kokoro-v1.0.fp16.onnx` and `voices-v1.0.bin`: the deeper Onyx voice, used when `voice_engine` is `kokoro`. It starts slower.
- `piper\en_US-lessac-medium.onnx` and `en_US-lessac-medium.onnx.json`: the backup voice (Piper), used if the chosen one can't load.
- `wakeword\`: put a custom openWakeWord `.onnx` model here if you train one, then type its full path in Settings > Wake word.
