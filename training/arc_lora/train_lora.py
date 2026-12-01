"""Category-adaptive LoRA training for one GPU lane (optional deps: requirements-training.txt).

    python training/arc_lora/train_lora.py --data data.jsonl --base <hf-model-id-or-path> \
        --hardware rtx_5060ti --category writing --out ~/arc-adapters/writing-rtx

Hyperparameters come from core/lora_plan.py (rank/alpha/lr/max_len, stepped down to
fit VRAM). Plain LoRA/QLoRA on ground truth here; teacher-KD weighting is exposed
as kd_weight in the plan and consumed by core/lora_kd_trainer.py. Intel XPU runs
need an XPU-enabled torch build and are experimental/untested.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from core.lora_plan import plan  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--base", required=True)
    ap.add_argument("--hardware", required=True, choices=["rtx_5060ti", "arc_b70"])
    ap.add_argument("--category", required=True)
    ap.add_argument("--base-params-b", type=float, default=7.0)
    ap.add_argument("--epochs", type=int, default=2)
    ap.add_argument("--out", required=True)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    cfg = plan(a.category, a.hardware, a.base_params_b)["plans"][a.hardware][a.category]
    print(json.dumps(cfg))
    if a.dry_run or not cfg["fits"]:
        sys.exit(0 if cfg["fits"] else "plan does not fit this GPU; pick a smaller base model")

    import torch
    from datasets import load_dataset
    from peft import LoraConfig, get_peft_model
    from transformers import AutoModelForCausalLM, AutoTokenizer, Trainer, TrainingArguments, DataCollatorForLanguageModeling

    tok = AutoTokenizer.from_pretrained(a.base)
    tok.pad_token = tok.pad_token or tok.eos_token
    kw = {"torch_dtype": torch.bfloat16}
    if cfg["device"] == "cuda":
        from transformers import BitsAndBytesConfig
        kw["quantization_config"] = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_compute_dtype=torch.bfloat16)
    model = AutoModelForCausalLM.from_pretrained(a.base, **kw)
    model.gradient_checkpointing_enable()
    model = get_peft_model(model, LoraConfig(r=cfg["rank"], lora_alpha=cfg["alpha"], lora_dropout=0.05,
                                             target_modules="all-linear", task_type="CAUSAL_LM"))
    ds = load_dataset("json", data_files=a.data)["train"].filter(lambda r: r["category"] == a.category)
    ds = ds.map(lambda r: tok(r["text"], truncation=True, max_length=cfg["max_len"]), remove_columns=ds.column_names)
    Trainer(model=model, train_dataset=ds,
            data_collator=DataCollatorForLanguageModeling(tok, mlm=False),
            args=TrainingArguments(output_dir=a.out, per_device_train_batch_size=1, gradient_accumulation_steps=8,
                                   learning_rate=cfg["lr"], num_train_epochs=a.epochs, bf16=True,
                                   logging_steps=10, save_strategy="epoch", report_to=[])).train()
    model.save_pretrained(a.out)


if __name__ == "__main__":
    main()
