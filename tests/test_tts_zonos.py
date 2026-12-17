"""ZONOS3 voice: voice names, stream format, install detection and the --tts choice (no download, no server)."""
import reflex_tts_zonos as z
import reflex_voice

VOICES = ["Savannah_en-American_F_1", "Imogen_en-British_F_1", "Liesel_de_F_1", "Wolfgang_de_M_1",
          "Gaspard_fr_M_1", "Rodrigo_es_M_1"]


def test_resolve_voice_default_per_language():
    assert z.resolve_voice(None, VOICES, "de") == "Wolfgang_de_M_1"
    assert z.resolve_voice(None, VOICES, "en") == "Savannah_en-American_F_1"
    assert z.resolve_voice(None, VOICES, "es") == "Rodrigo_es_M_1"  # Ximena not in this list -> any Spanish voice
    assert z.resolve_voice(None, VOICES, None) is None  # model default
    assert z.resolve_voice(None, [], "de") is None


def test_resolve_voice_by_name():
    assert z.resolve_voice("liesel", VOICES, "de") == "Liesel_de_F_1"
    assert z.resolve_voice("Liesel_de_F_1", VOICES, "en") == "Liesel_de_F_1"
    assert z.resolve_voice("imo", VOICES, None) == "Imogen_en-British_F_1"
    assert z.resolve_voice("serena", VOICES, "de") is None


def test_pcm_format():
    assert z.pcm_format("audio/pcm;rate=44100;encoding=signed-int;bits=16") == (44100, 1)
    assert z.pcm_format("audio/pcm;rate=24000;channels=2;encoding=signed-int;bits=16") == (24000, 2)
    assert z.pcm_format("") == (44100, 1)


def test_installed_needs_server_and_exact_model_sizes(tmp_path):
    assert not z.installed(tmp_path)
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "llama-server.exe").write_bytes(b"x")
    (tmp_path / "model").mkdir()
    for f in z.MODEL_FILES:
        (tmp_path / "model" / f["name"]).write_bytes(b"short")
    assert not z.installed(tmp_path)  # wrong sizes, e.g. an interrupted download


def test_pinned_downloads_point_to_official_sources():
    assert z.LLAMA_ZIP["url"].startswith("https://github.com/ggml-org/llama.cpp/releases/download/")
    for f in [z.LLAMA_ZIP, *z.MODEL_FILES]:
        assert len(f["sha256"]) == 64 and f["size"] > 0
    for f in z.MODEL_FILES:
        assert f["url"].startswith(f"https://huggingface.co/ggml-org/ZONOS3-Mini-GGUF/resolve/{z.HF_REV}/")


def test_make_speaker_zonos_not_installed_falls_back_to_windows(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("STORMRIDER_TTS_ZONOS_DIR", str(tmp_path))
    sp, name = reflex_voice.make_speaker("zonos", "de", None, enabled=False)
    assert name == "off"
    sp, name = reflex_voice.make_speaker("zonos", "de", None)
    assert name == "windows"
    assert "stormrider setup --tts zonos" in capsys.readouterr().out
