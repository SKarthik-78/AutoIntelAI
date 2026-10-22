Copy these folders/files into C:\AutoIntelAI (same layout):
  rag\      local knowledge base (TF-IDF search, works offline). Add your own .txt/.md notes to
            rag\AutoIntel_RAG_Files\knowledge\ or PDF manuals to rag\AutoIntel_RAG_Files\manuals\ (needs: pip install pypdf)
  voice\    speech_to_text.py and text_to_speech.py (needs: pip install SpeechRecognition pyaudio pyttsx3)
  backend\voice.py   more voice commands
  tests\test_rag_voice.py
If you already have your own working rag\ or voice\ folders, keep yours and copy only backend\voice.py and the tests.
Test:  python -m rag.AutoIntel_RAG_Files.rag_pipeline "engine overheating"
       python -m pytest -q
