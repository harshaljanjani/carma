import argparse
import json
import math
import random
import time
import tomllib
from pathlib import Path

import torch
from peft import LoraConfig, get_peft_model
from transformers import AutoModelForCausalLM, AutoTokenizer

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "training"
READER = tomllib.loads((ROOT / "models.toml").read_text())["providers"]["reader"]["prompts"]
PROMPTS = {"intent": READER["IntentClassification"], "filters": READER["FilterQuery"]}
LORA = {"r": 16, "lora_alpha": 32, "lora_dropout": 0.05, "target_modules": "all-linear", "task_type": "CAUSAL_LM"}


def load(name):
    return [json.loads(line) for line in (DATA / f"{name}.jsonl").read_text().splitlines()]


def encode(tokenizer, row):
    chat = [{"role": "system", "content": PROMPTS[row["task"]]}, {"role": "user", "content": row["message"]}]
    asked = tokenizer.apply_chat_template(chat, add_generation_prompt=True, enable_thinking=False, tokenize=False)
    answer = json.dumps(row["answer"], ensure_ascii=False, separators=(",", ":")) + tokenizer.eos_token
    asked, answer = (tokenizer(text, add_special_tokens=False)["input_ids"] for text in (asked, answer))
    return asked + answer, [-100] * len(asked) + answer


def batch(rows, pad):
    longest = max(len(ids) for ids, _ in rows)
    ids = torch.tensor([ids + [pad] * (longest - len(ids)) for ids, _ in rows])
    labels = torch.tensor([labels + [-100] * (longest - len(labels)) for _, labels in rows])
    mask = torch.tensor([[1] * len(ids) + [0] * (longest - len(ids)) for ids, _ in rows])
    return {"input_ids": ids.cuda(), "labels": labels.cuda(), "attention_mask": mask.cuda()}


def loss_of(model, inputs):
    labels = inputs.pop("labels")
    answers = (labels != -100).any(0).nonzero().squeeze(1)
    logits = model(**inputs, logits_to_keep=answers - 1).logits
    return torch.nn.functional.cross_entropy(logits.float().flatten(0, 1), labels[:, answers].flatten())


@torch.no_grad()
def loss_on(model, rows, pad, size):
    model.eval()
    losses = [loss_of(model, batch(rows[i : i + size], pad)).item() for i in range(0, len(rows), size)]
    model.train()
    return sum(losses) / len(losses)


def main(args):
    torch.manual_seed(args.seed)
    rng = random.Random(args.seed)
    tokenizer = AutoTokenizer.from_pretrained(args.model, revision=args.revision)
    model = AutoModelForCausalLM.from_pretrained(args.model, revision=args.revision, dtype=torch.bfloat16).cuda()
    model = get_peft_model(model, LoraConfig(**LORA))
    model.print_trainable_parameters()
    pad = tokenizer.pad_token_id
    train, check = ([encode(tokenizer, row) for row in load(name)] for name in ("train", "check"))
    train = train[: int(len(train) * args.share)]
    steps = args.epochs * math.ceil(len(train) / args.batch)
    optimizer = torch.optim.AdamW((p for p in model.parameters() if p.requires_grad), lr=args.lr, weight_decay=0.01)
    warm = max(1, steps // 20)
    schedule = torch.optim.lr_scheduler.LambdaLR(
        optimizer, lambda step: min((step + 1) / warm, 0.5 * (1 + math.cos(math.pi * step / steps)))
    )
    history, step, began = [], 0, time.time()
    for epoch in range(args.epochs):
        rng.shuffle(train)
        for start in range(0, len(train), args.batch):
            loss = loss_of(model, batch(train[start : start + args.batch], pad))
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
            schedule.step()
            optimizer.zero_grad()
            step += 1
            if step % 50 == 0 or step == steps:
                history.append({"step": step, "epoch": epoch + 1, "train_loss": round(loss.item(), 4),
                                "check_loss": round(loss_on(model, check, pad, args.batch), 4)})
                print(history[-1], flush=True)
    out = ROOT / "data" / "training" / args.name
    model.save_pretrained(out)
    tokenizer.save_pretrained(out)
    record = {"args": vars(args), "lora": LORA, "examples": len(train), "seconds": round(time.time() - began),
              "peak_gpu_gb": round(torch.cuda.max_memory_allocated() / 1e9, 1), "history": history}
    (out / "training.json").write_text(json.dumps(record, indent=1) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("name")
    parser.add_argument("--model", default="Qwen/Qwen3.5-0.8B")
    parser.add_argument("--revision", default="2fc06364715b967f1860aea9cf38778875588b17")
    parser.add_argument("--share", type=float, default=1)
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--batch", type=int, default=16)
    parser.add_argument("--lr", type=float, default=2e-4)
    parser.add_argument("--seed", type=int, default=0)
    main(parser.parse_args())
