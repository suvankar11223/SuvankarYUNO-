<div align="center">

# YUNO

**A chat assistant you can interrupt. Change your mind mid-reply, and only your latest request takes effect.**

It keeps reminders, remembers what you tell it, and runs on your own computer with a small local model.

[![CI](https://github.com/suvankar11223/SuvankarYUNO-/actions/workflows/ci.yml/badge.svg)](https://github.com/suvankar11223/SuvankarYUNO-/actions/workflows/ci.yml)

[Quick start](#quick-start) · [How it works](#how-it-works) · [Results](#results) · [Limits](#limits) · [Documentation](#documentation)

</div>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/interruption-dark.png">
  <img alt="A YUNO conversation. The message Remind me tomorrow at 5 pm to call Nisha is marked Interrupted. After Actually make it 6 pm, one reminder is set, for 6:00 PM." src="docs/images/interruption-light.png">
</picture>

*The second message arrived while YUNO was still answering the first. One reminder exists, for 6 pm. The screenshots use example data and a scripted stand-in for the model.*

## The problem

Small models that fit on a laptop make mistakes. They invent actions, miss corrections and save things nobody said. An assistant that acts on their output directly will set the wrong reminder.

YUNO treats everything the model says as a **proposal**. Ordinary code checks it against your own words, works out the date, and saves it only if your request is still the latest one.

## What it does

| Feature | What you get |
|---|---|
| **Interruption** | Send a new message at any time. The old reply stops, and nothing it proposed can be saved late. |
| **Reminders** | Create, move, cancel and complete them in plain language. If the task or time is unclear, YUNO asks. |
| **Memory** | Facts carry over between conversations. Each one shows the words it came from, and you can correct or forget it. |
| **Privacy** | Private messages are only ever sent to the local model. If it is not running, YUNO says so and does not use the cloud. |
| **Routing** | Local first. An optional cloud model handles complex requests, and each reply shows where it was answered. |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/memory-dark.png">
  <img alt="The Memory page. Home city is Mumbai, with the sentence it came from and the older value, Pune, marked Replaced." src="docs/images/memory-light.png">
</picture>

## Quick start

You need Windows, Python 3.11 or newer, and [Ollama](https://ollama.com) running.

```powershell
git clone https://github.com/suvankar11223/SuvankarYUNO-.git
cd SuvankarYUNO-
ollama pull qwen2.5:1.5b
powershell -ExecutionPolicy Bypass -File .\run.ps1
```

Open <http://127.0.0.1:8000>. The first start also installs the Python packages. No API key is needed.

**Example:** send the first message, then the second before the reply finishes.

```text
You    Remind me tomorrow at 5 pm to call Nisha
You    Actually make it 6 pm

YUNO   Reminder set: Call Nisha. Tomorrow, 6:00 PM
```

To add a cloud model or change a limit, see [Configuration](docs/CONFIGURATION.md).

## How it works

### One message, from start to finish

```mermaid
sequenceDiagram
    actor You
    participant Y as Orchestrator
    participant M as Model
    participant C as Checks
    participant D as SQLite

    You->>Y: Remind me at 5 pm to call Nisha
    Y->>D: Save message, start reply 1
    Y->>M: Ask for a proposal
    You->>Y: Actually make it 6 pm
    Y->>D: Save message, replace reply 1 with reply 2
    Note over Y,D: Reply 1 can no longer save anything
    Y->>M: Ask again, with both messages
    M-->>C: Proposal: remind, call Nisha
    C->>C: Did the user ask for this? What time did they say?
    C->>D: Is reply 2 still the latest? Save reply and reminder together
    D-->>You: Reminder set for 6 pm
```

Stopping the old reply only saves computing time. The safety comes from the last step: the "still the latest?" check and the save happen in **one database transaction**, so a late result has no gap to slip through.

### Architecture

<div align="center">
  <img alt="Architecture in four parts. The browser client sends requests to the FastAPI server. The server starts a turn in the conversation core, which picks a route, builds the prompt and calls a local or cloud model. Validated actions go to the durable state layer, where the action store writes to SQLite and the reminder dispatcher loads due reminders." src="docs/images/architecture.webp" width="720">
</div>

Drawn with [GitDiagram](https://gitdiagram.com/suvankar11223/suvankaryuno-), slightly simplified: in the code, `orchestrator.py` calls the model providers after the router has chosen one, and `agent.py` calls the time parser.

| Layer | Job | Never does |
|---|---|---|
| **Browser client** · [`web/`](web) | Shows the conversation and ignores out-of-date events | Decide what is true |
| **Server entry** · [`api.py`](yuno/api.py), [`security.py`](yuno/security.py) | Identity, limits, HTTP and WebSocket | Run the conversation itself |
| **Conversation core** · [`orchestrator.py`](yuno/orchestrator.py), [`agent.py`](yuno/agent.py), [`routing.py`](yuno/routing.py) | Picks a model, runs it and checks its proposal | Let the model act directly |
| **Durable state** · [`store.py`](yuno/store.py), [`dispatcher.py`](yuno/dispatcher.py) | Saves in one transaction and delivers reminders | Call a model while saving |

More detail: [ARCHITECTURE.md](ARCHITECTURE.md).

## Results

77 fixed test cases, run with `qwen2.5:1.5b` on a laptop processor. Both columns use the same model; only YUNO's checks differ.

| | Model alone | With YUNO |
|---|---:|---:|
| Task done correctly | 20 / 77 (26%) | **72 / 77 (94%)** |
| Changes extracted exactly | 15 / 41 (37%) | **38 / 41 (93%)** |
| Wrong or unrequested changes | 56 / 77 (73%) | **0 / 77 (0%)** |

A full reply took 4.7 seconds at the median and 9.3 seconds at the 95th percentile. An earlier version scored 65 / 77 on these same cases and was then improved, so 94% is not a score on unseen data. [Raw results](evals/results/qwen2.5-1.5b-test.json) · [Test cases](evals/cases.jsonl)

Automated tests also cover forced races, crashes and restarts, privacy, security and the interface in a real browser. Two [TLA+ models](verification) check the interruption and reminder rules. [How to run the tests](docs/TESTING.md)

## Limits

- **Text only.** There is no voice input.
- **Reminders appear inside YUNO.** There is no email, SMS or push.
- **The small model still misses things.** The 5 failed cases were requests it left out or answers it skipped.
- **Automatic privacy detection is pattern-based.** It catches common identifiers. Turn on **Private** when it matters.
- **One server process.** YUNO is built to run on your own computer, not to serve many users at scale.

See [known limitations](docs/engineering/KNOWN_LIMITATIONS.md) and the [security assessment](docs/engineering/SECURITY_ASSESSMENT.md).

## Documentation

| Read this | For |
|---|---|
| [Architecture](ARCHITECTURE.md) | Components, message lifecycle and security boundaries |
| [Design decisions](docs/engineering/architecture-decisions.md) | What was chosen, what was rejected and why |
| [Verification matrix](docs/engineering/verification-matrix.md) | Which test proves which behaviour |
| [Demo script](docs/engineering/DEMO_SCRIPT.md) | A short walkthrough |
| [Configuration](docs/CONFIGURATION.md) · [Testing](docs/TESTING.md) · [Deployment](docs/engineering/DEPLOYMENT_GUIDE.md) | Running it yourself |
| [Product experience](docs/product-experience/FINAL_PRODUCT_REVIEW.md) | Interface design and accessibility |

Built by Suvankar Nayak for the Langent technical assignment.
