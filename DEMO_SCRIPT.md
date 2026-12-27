# YUNO — Five-Minute Technical Demonstration Script

## Setup
Start Ollama (`ollama serve` with `qwen2.5:1.5b` pulled) and run `.\run.ps1`. Open `http://127.0.0.1:8000`.

## Scenarios

1. **Normal Conversation (~30s)**
   - Send: `What is the capital of Japan?`
   - Observe: Streamed reply mentioning Tokyo; open **Activity** panel to show local route (`qwen2.5:1.5b`), execution state (`Idle` after completion), latency, and token counts.
2. **Memory Creation & Retrieval (~45s)**
   - Send: `Remember that I live in Pune`
   - Open **Memory** panel: observe `Home city: Pune` with verbatim quote provenance.
   - Click **New conversation** and send: `Where do I live?` -> observe YUNO retrieves `Pune` across conversations.
3. **Memory Correction (~30s)**
   - In **Memory** panel (or chat: `I moved to Mumbai`), correct `Home city` to `Mumbai`.
   - Ask `Where do I live?` -> observe `Mumbai` supersedes `Pune`.
4. **Ambiguous Request & Clarification (~30s)**
   - Send: `Set a reminder for tomorrow at 9 am`
   - Observe: YUNO refuses to invent a task title and asks `"What should I remind you about?"`; **Reminders** panel remains empty.
5. **Interruption During Generation (~45s)**
   - Send: `Remind me tomorrow at 5 pm to call Nisha`
   - While streaming, immediately send: `Actually make it 6 pm`
   - Observe: First reply is set aside as interrupted; only **one** reminder (`Call Nisha`) is created for `6:00 pm`.
6. **Prevention of Unintended Mutations (~30s)**
   - Send: `Forget that I live in Mumbai` (or `Remind me tomorrow at 5 pm to call Nisha` followed immediately by `Never mind, cancel that`).
   - Observe: Zero unintended reminder/memory mutations are committed.
7. **Ollama Unavailable Behaviour (~30s)**
   - Stop Ollama temporarily and toggle **Private** mode. Send a private message.
   - Observe: Banner reports local model unavailable; private turn fails closed explicitly without routing to cloud. Restart Ollama.
8. **Persistence After Restart (~30s)**
   - Stop `uvicorn` (`Ctrl+C`) and re-run `.\run.ps1`. Reload `http://127.0.0.1:8000`.
   - Observe: Conversation history, reminders, and memory facts are restored intact from `data/yuno.sqlite3`.
