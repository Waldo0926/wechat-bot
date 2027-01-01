"""The calls embed.py and rerank.py make into the optional packages (requirements-rag.txt).

Both modules only log a model that fails to load, so a release that drops a call would leave the bot on word matches
with every other test green. A small tokenizer built here stands in for the real one: nothing is downloaded."""
import inspect

import pytest

tokenizers = pytest.importorskip("tokenizers")
hub = pytest.importorskip("huggingface_hub")
ort = pytest.importorskip("onnxruntime")


def small_tokenizer(tmp_path):
    from tokenizers import Tokenizer, models, pre_tokenizers
    built = Tokenizer(models.WordLevel({"[PAD]": 0, "[UNK]": 1, "when": 2, "is": 3, "census": 4}, unk_token="[UNK]"))
    built.pre_tokenizer = pre_tokenizers.Whitespace()
    file = tmp_path / "tokenizer.json"
    built.save(str(file))
    return Tokenizer.from_file(str(file))


def test_tokenizer_truncates_and_pads_a_batch(tmp_path):
    tokenizer = small_tokenizer(tmp_path)
    tokenizer.enable_truncation(3)
    tokenizer.enable_padding()
    long, short = tokenizer.encode_batch(["when is census when", "census"])
    assert long.ids == [2, 3, 4]
    assert short.ids == [4, 0, 0]
    assert short.attention_mask == [1, 0, 0]
    assert len(short.type_ids) == 3


def test_tokenizer_takes_question_and_passage_pairs(tmp_path):
    tokenizer = small_tokenizer(tmp_path)
    tokenizer.enable_truncation(8)
    tokenizer.enable_padding()
    first, second = tokenizer.encode_batch([("when is", "census"), ("census", "is")])
    assert first.ids == [2, 3, 4]
    assert len(second.ids) == len(first.ids)


def test_model_download_and_session_arguments():
    assert {"cache_dir", "allow_patterns"} <= set(inspect.signature(hub.snapshot_download).parameters)
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    assert "CPUExecutionProvider" in ort.get_available_providers()
