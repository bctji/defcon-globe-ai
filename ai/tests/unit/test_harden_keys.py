"""What `defcon-player` makes of keys and of names on its command line, and what it advises."""

from __future__ import annotations

import random
import string
import sys

import pytest

from defcon_ai import doctor
from defcon_ai.player import keys, main
from defcon_ai.player.keys import Secret, looks_like_a_key, redact


def test_without_the_sdk_the_advice_names_the_folder_and_no_package_on_an_index(monkeypatch: pytest.MonkeyPatch) -> None:
    """There is no project of our name on PyPI. Whoever registered it would have his code installed by everybody who follows such advice."""
    monkeypatch.setitem(sys.modules, "defcon_ai.player.claude", None)               # An import that fails, as without Anthropic's SDK
    with pytest.raises(main.Misuse) as refused:
        main.make_model(main.build_parser().parse_args([]))
    assert doctor.how_to_install("anthropic") in str(refused.value) and "defcon-ai[" not in str(refused.value)


# ---------------------------------------------------------------------------------------------------------------------
# Keys and names

NAMES = """
nous-hermes-2-mixtral-8x7b-dpo-awq-gptq-4bit  deepseek-r1-distill-qwen-14b-japanese-q4_k_m  mistral-small-24b-instruct-2501-abliterated-gguf  Qwen3-30B-A3B-Instruct-2507-UD-Q4_K_XL.gguf
Qwen3-Coder-480B-A35B-Instruct-1M-UD-IQ1_S-00001-of-00004.gguf  Meta-Llama-3.1-70B-Instruct-Q4_K_M-00001-of-00002.gguf  Llama-4-Maverick-17B-128E-Instruct-FP8  gpt-oss-20b-Derestricted-MXFP4_MOE.gguf
Llama-3.3-70B-Instruct-abliterated-finetuned-LORABLATED  phi-4-mini-instruct-onnx-int4-rtn-block-32-acc-level-4  TheBloke_Nous-Hermes-2-Mixtral-8x7B-DPO-AWQ_gptq-4bit-32g-actorder_True
gemma-3n-E4B-it-UD-IQ2_XXS  MiniMax-M2.1-REAP-139B-A10B  InternVL3_5-241B-A28B-Instruct  moondream2-20250414-GGUF  qwen3_30b_a3b_instruct_2507_q4_k_m_imatrix_unsloth_dynamic  command-r+
qwen3:4b  qwen3-coder:480b-cloud  deepseek-r1:671b-0528-q4_K_M  nous-hermes2-mixtral:8x7b-dpo-q4_K_M  huihui_ai/qwen3-abliterated:30b-a3b-q4_K_M  hf.co/unsloth/Qwen3-30B-A3B-GGUF:UD-Q4_K_XL
registry.ollama.ai/library/mistral-nemo:12b-instruct-2407-q4_K_M  anthropic/claude-opus-5.6  cognitivecomputations/dolphin-mistral-24b-venice-edition:free  accounts/fireworks/models/llama4-maverick-instruct-basic
accounts/my-account-1a2b3c/deployedModels/llama-v3p1-8b-instruct-9f8e7d6c  @cf/meta/llama-3.3-70b-instruct-fp8-fast  publishers/google/models/gemini-2.5-pro-preview-05-06
projects/123456789012/locations/us-central1/endpoints/4567890123456789012  us.anthropic.claude-opus-4-1-20250805-v1:0  arn:aws:bedrock:us-east-1:123456789012:application-inference-profile/a1b2c3d4e5f6
ft:gpt-4o-mini-2024-07-18:personal::AbCdEfGh  tuned:strategy-7f3a9c21-4b6d-4e8f-9a0b-1c2d3e4f5a6b  hf-internal-testing/tiny-random-LlamaForCausalLM  lmstudio-community/DeepSeek-Coder-V2-Lite-Instruct-GGUF
meta/llama-2-70b-chat:02e509c789964a7ea8736978a43525956ef40397be9033abf9fd2badfe68c9e3  somebody/Qwen3-8B@0123456789abcdef0123456789abcdef01234567
/root/.ollama/models/blobs/sha256-6a0746a1ec1aef3e7ec53868f220ff6e389f6f8ef87a01d77c96807de94ca2aa  /models/unsloth/Qwen3-Next-80B-A3B-Instruct-GGUF/Qwen3-Next-80B-A3B-Instruct-UD-Q4_K_XL.gguf
C:\\models\\mistral-small-24b-instruct-2501-abliterated.Q4_K_M.gguf  DavidAU/Llama-3.2-8X3B-MOE-Dark-Champion-Instruct-uncensored-abliterated-18.4B-GGUF  my-finetune-of-qwen3-for-defcon-2026-12-24
sk-llama-3-8b-instruct  slovak-nlp/mistral-sk-instruct-v2-gguf  hf_mistral-7b-instruct-v0.3  xai-org/grok-2  xai/grok-4-fast-reasoning
NousHermes2Mixtral8x7BDPO  DeepSeekCoderV2LiteInstructQ4KM  qwen330ba3binstruct2507q4km  LLaMA38BInstructQ4KM  InternLM2Chat20BSFTQ8  gemma327bitqatq40gguf  Qwen330BTHINKING2507Q4KM
OPENAI_COMPATIBLE_ENDPOINT_API_KEY_FOR_LOCAL_SERVER  MYCOMPANYINTERNALOPENAIGATEWAYKEY2  Donaudampfschifffahrtsgesellschaftskapitaen
""".split() + ["Claude", "Claude (Opus 5.6)", "The Commander Of The Northern Fleet And All Of Its Submarines", "http://localhost:11434/v1", ""]

SMALL, LARGE, DIGITS = string.ascii_lowercase, string.ascii_uppercase, string.digits
HEX, ALL = DIGITS + "abcdef", SMALL + LARGE + DIGITS
# How keys are made, as the providers' own documentation shows it: a beginning, and so many letters by chance. No key stands here, and none that is made here is one
FORMATS = {
    "Anthropic": ("sk-ant-api03-", ALL + "-_", 95), "Anthropic, signed in": ("sk-ant-oat01-", ALL + "-_", 95), "OpenAI": ("sk-", ALL, 48), "OpenAI, project": ("sk-proj-", ALL + "-_", 124), "OpenRouter": ("sk-or-v1-", HEX, 64),
    "DeepSeek": ("sk-", HEX, 32), "xAI": ("xai-", ALL, 80), "Groq": ("gsk_", ALL, 52), "Google": ("AIzaSy", ALL + "-_", 33), "Google, new": ("AQ.Ab8", ALL + "-_", 47), "GitHub": ("ghp_", ALL, 36), "Hugging Face": ("hf_", SMALL + LARGE, 34),
    "Perplexity": ("pplx-", ALL, 48), "NVIDIA": ("nvapi-", ALL + "-_", 64), "Together, new": ("tgp_v1_", ALL + "-_", 43), "Cerebras": ("csk-", SMALL + DIGITS, 48), "Replicate": ("r8_", ALL, 37), "Fireworks": ("fw_", ALL, 24),
    "Amazon": ("ABSK", ALL + "+/", 128), "a signed token": ("eyJhbGciOiJIUzI1NiJ9.eyJ", ALL + "-_", 90), "Mistral": ("", ALL, 32), "Cohere": ("", ALL, 40), "Azure": ("", HEX, 32), "Azure, new": ("", ALL, 84), "Together": ("", HEX, 64),
}


@pytest.mark.parametrize("name", NAMES)
def test_a_name_is_no_key(name: str) -> None:
    assert not looks_like_a_key(name)


@pytest.mark.parametrize("provider", FORMATS)
def test_a_key_is_no_name(provider: str) -> None:
    beginning, letters, count = FORMATS[provider]
    chance = random.Random(provider)
    for _ in range(200):
        key = beginning + "".join(chance.choice(letters) for _ in range(count))
        assert looks_like_a_key(key), key
        assert looks_like_a_key(f"  {key}\n") and looks_like_a_key(f"Bearer {key}") and looks_like_a_key(f"API_KEY={key}")


def test_keys_that_are_made_of_groups() -> None:
    chance = random.Random(1)
    groups = ["".join(chance.choice(HEX) for _ in range(count)) for count in (8, 4, 4, 4, 12)]
    assert looks_like_a_key("-".join(groups)) and not looks_like_a_key("my-model-" + "-".join(groups))
    assert looks_like_a_key("".join(chance.choice(HEX) for _ in range(32)) + "." + "".join(chance.choice(ALL) for _ in range(16)))


def test_what_a_variable_for_keys_holds_is_a_key_whatever_it_looks_like(monkeypatch: pytest.MonkeyPatch) -> None:
    """Somebody who runs his own server has chosen the key himself. `--model $MY_SERVER_KEY` is a slip of the hand, and it would send the key along as a name."""
    chosen = "open sesame, my friend"
    assert not looks_like_a_key(chosen)
    monkeypatch.setenv("MY_SERVER_KEY", chosen)
    monkeypatch.setenv("OPENAI_API_KEY", "ollama")
    assert looks_like_a_key(chosen) and not looks_like_a_key("ollama"), "what people write if no key is needed is often the name of something"


@pytest.mark.parametrize("option", ["--model", "--name", "--key-env"])
def test_a_key_on_the_command_line_is_refused_and_not_repeated(option: str) -> None:
    key = "sk-ant-" + "Not4Key" * 6
    with pytest.raises(main.Misuse, match="That looks like a key") as refused:
        main.make_model(main.build_parser().parse_args(["--provider", "openai", option, key]))
    assert key not in str(refused.value)


def test_a_local_model_with_a_long_name_can_play() -> None:
    long = "deepseek-r1-distill-qwen-14b-japanese-q4_k_m"
    model, _ = main.make_model(main.build_parser().parse_args(["--base-url", "http://127.0.0.1:9/v1", "--model", long]))
    assert model is not None and model.name == long


def test_keys_are_taken_out_whole_in_whatever_order_they_are_known() -> None:
    """A user name can stand in one variable, and the same with his password behind it in another."""
    short, long = Secret("tester"), Secret("tester:not-a-password")
    for known in ([short, long], [long, None, short]):
        assert redact("401: tester:not-a-password is wrong, tester", known) == "401: [key] is wrong, [key]"


def test_ctrl_d_at_the_question_for_the_key_is_no_key(monkeypatch: pytest.MonkeyPatch) -> None:
    def ended(prompt: str) -> str:
        raise EOFError

    monkeypatch.setattr(keys.getpass, "getpass", ended)
    monkeypatch.setattr(keys.sys, "stdin", type("Terminal", (), {"isatty": lambda self: True})())
    with pytest.raises(ValueError, match="No key was typed."):
        keys.ask("Anthropic API key")
