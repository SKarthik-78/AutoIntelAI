"""
speech_to_speech.py
----------------------------------------------------
AutoIntel AI

Speech → AI → Speech
----------------------------------------------------
"""

import requests

from voice.speech_to_text import listen
from voice.text_to_speech import text_to_speech
from voice.speaker import play_audio
from voice.voice_config import FASTAPI_URL


def start_voice_assistant() -> tuple[str, str]:

    print("🎤 Voice Assistant Started")

    question = listen()

    if question.strip() == "":
        return "", "No speech detected."

    response = requests.post(
        FASTAPI_URL,
        json={
            "question": question
        },
        timeout=30
    )

    response.raise_for_status()

    answer = response.json().get(
        "response",
        "No response received."
    )

    text_to_speech(answer)

    play_audio("voice/output.wav")

    return question, answer


if __name__ == "__main__":

    q, a = start_voice_assistant()

    print()

    print("Question:")
    print(q)

    print()

    print("Answer:")
    print(a)