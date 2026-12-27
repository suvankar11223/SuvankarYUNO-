# YUNO — Demo Script

1. **Start YUNO**: Run `.\run.ps1` and open `http://127.0.0.1:8000`.
2. **Interruption & Redirect**: Send *"Remind me tomorrow at 5 pm to call Nisha"*. While streaming, immediately send *"Actually make it 6 pm"*. Show the interrupted reply set aside cleanly and only one reminder created for 6:00 pm.
3. **Stop**: Send a message and click **Stop** (or press `Escape`) mid-stream. Show partial text preserved as stopped and zero side effects committed.
4. **Memory & Cross-Conversation Correction**: Say *"Remember that I live in Pune"*. Open **Memory** panel, verify quote provenance, correct to *"Mumbai"*, start a **New conversation**, and ask *"Where do I live?"*.
5. **Privacy Mode**: Toggle **Private**, send a sensitive note, and open **Activity** (Control Room) to show local-only routing and live execution state.
6. **Export & Delete**: Open **Settings**, click **Export your data** to download `yuno-export.json`, then type `delete everything` to erase all data across tabs.
