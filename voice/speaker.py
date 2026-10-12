"""
speaker.py
----------------------------------------------------
AutoIntel AI

Play WAV Audio
----------------------------------------------------
"""

import sounddevice as sd
import soundfile as sf


def play_audio(audio_file: str) -> None:
    """
    Play a WAV audio file.
    """

    try:

        data, samplerate = sf.read(audio_file)

        sd.play(data, samplerate)

        sd.wait()

        print("✅ Audio Played Successfully")

    except FileNotFoundError:

        print(f"❌ Audio file not found: {audio_file}")

    except Exception as e:

        print(f"❌ Error playing audio: {e}")


if __name__ == "__main__":

    play_audio("voice/output.wav")