import os
import requests
import wave
import struct
import math

# Create test audio
with wave.open('test.wav', 'w') as f:
    f.setnchannels(1)
    f.setsampwidth(2)
    f.setframerate(16000)
    for x in range(16000):
        f.writeframesraw(struct.pack('<h', int(math.sin(x/10.0)*1000)))

api_key = os.environ.get('SARVAM_API_KEY', '').strip()

r_stt = requests.post(
    'https://api.sarvam.ai/speech-to-text',
    headers={'api-subscription-key': api_key},
    data={'model': 'saaras:v3', 'mode': 'translate', 'language_code': 'ta-IN'},
    files={'file': open('test.wav', 'rb')}
)
print('STT API response:', r_stt.status_code, r_stt.text)
