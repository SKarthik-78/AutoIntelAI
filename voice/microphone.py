import sounddevice as sd
from scipy.io.wavfile import write
import tempfile


def record_audio(duration: int = 5, sample_rate: int = 16000) -> str:
    print("🎤 Speak now...")

    recording = sd.rec(
        int(duration * sample_rate),
        samplerate=sample_rate,
        channels=1,
        dtype="int16"
    )

    sd.wait()

    temp = tempfile.NamedTemporaryFile(
        suffix=".wav",
        delete=False
    )

    write(temp.name, sample_rate, recording)

    return temp.name