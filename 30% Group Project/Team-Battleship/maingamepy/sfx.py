"""Battleship sound effects + cached Edge Neural announcer voice.

Place beside client.py. First-time neural voice generation needs internet.
Install once on Windows: py -m pip install edge-tts pygame
Run: py sfx.py
"""
import asyncio
import math
import os
import queue
import random
import shutil
import struct
import subprocess
import sys
import threading
import time
import wave

RATE = 22050
BASE = os.path.dirname(os.path.abspath(__file__))
SND_DIR = os.path.join(BASE, "sounds_v2")
VOICE_DIR = os.path.join(BASE, "voice_cache")
NAMES = ["click", "place", "fire_hit", "fire_miss", "sunk", "win", "lose"]
VOICE = "en-US-GuyNeural"  # Natural, deep male neural voice


def _n(d): return int(RATE * d)
def sine(f, dur, vol=1.0, decay=6.0):
    n = _n(dur)
    return [math.sin(2 * math.pi * f * i / RATE) * vol * math.exp(-decay * i / n) for i in range(n)]
def sweep(f0, f1, dur, vol=1.0, decay=4.0):
    n, ph, out = _n(dur), 0.0, []
    for i in range(n):
        ph += 2 * math.pi * (f0 + (f1-f0)*i/n) / RATE
        out.append(math.sin(ph) * vol * math.exp(-decay*i/n))
    return out
def noise(dur, vol=1.0, decay=5.0):
    n = _n(dur)
    return [random.uniform(-1, 1)*vol*math.exp(-decay*i/n) for i in range(n)]
def lowpass(x, a):
    y, p = [], 0.0
    for s in x:
        p += a*(s-p); y.append(p)
    return y
def highpass(x, a): return [s-l for s,l in zip(x, lowpass(x,a))]
def mix(*tracks):
    out = [0.0]*max(map(len, tracks))
    for t in tracks:
        for i,s in enumerate(t): out[i] += s
    return out
def delay(x, sec): return [0.0]*_n(sec)+x
def cat(*tracks):
    out=[]
    for t in tracks: out += t
    return out
def norm(x, peak=.92):
    m=max((abs(s) for s in x), default=1.0) or 1.0
    return [s/m*peak for s in x]
def _write(name, samples):
    os.makedirs(SND_DIR, exist_ok=True)
    with wave.open(os.path.join(SND_DIR,name+'.wav'),'wb') as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(RATE)
        w.writeframes(b''.join(struct.pack('<h',int(s*32767)) for s in norm(samples)))
def _note(f,d): return mix(sine(f,d,1,2.5),sine(2*f,d,.45,3),sine(3*f,d,.2,3.5))


def ensure_sounds():
    if all(os.path.isfile(os.path.join(SND_DIR,n+'.wav')) for n in NAMES): return
    os.makedirs(SND_DIR, exist_ok=True)
    cannon = mix(lowpass(noise(.42,1,7),.28), sweep(145,35,.58,1.5,4), highpass(noise(.09,.8,22),.5))
    blast = mix(lowpass(noise(1.15,1.5,2.8),.16), sweep(78,25,1.15,1.8,2.6), lowpass(noise(.2,.8,14),.4))
    splash = mix(highpass(lowpass(noise(.85,1,4),.48),.2), delay(sweep(260,950,.12,.7,7),.1), delay(sweep(330,1100,.1,.5,8),.25), delay(sweep(220,850,.12,.4,8),.4))
    rumble = mix(lowpass(noise(1.5,.9,2),.09),sweep(260,35,1.5,.7,2))
    _write('click', sine(850,.055,.8,18))
    _write('place', mix(sine(150,.23,1,12),sine(230,.2,.65,14),highpass(noise(.06,.7,30),.4)))
    _write('fire_hit', mix(cannon,delay(blast,.28)))
    _write('fire_miss', mix(cannon,delay(splash,.48)))
    _write('sunk', mix(cannon,delay(blast,.25),delay(rumble,.85)))
    _write('win', cat(_note(523,.16),_note(659,.16),_note(784,.16),_note(1047,.24),_note(784,.14),_note(1047,.7)))
    _write('lose', cat(_note(392,.3),_note(370,.3),_note(349,.35),_note(262,.95)))


def play(name):
    path=os.path.join(SND_DIR,name+'.wav')
    if not os.path.isfile(path): return
    try:
        if sys.platform.startswith('win'):
            import winsound
            winsound.PlaySound(path,winsound.SND_FILENAME|winsound.SND_ASYNC)
        elif sys.platform=='darwin': subprocess.Popen(['afplay',path],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        else:
            for cmd in (['paplay'],['aplay','-q'],['play','-q']):
                if shutil.which(cmd[0]):
                    subprocess.Popen(cmd+[path],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL); break
    except Exception: pass


# Cached neural voice; falls back to built-in Windows speech if dependencies/network unavailable.
_speech_q=queue.Queue(maxsize=3)
_worker_started=False
_mixer_ready=False

def _fallback_say(text):
    if sys.platform.startswith('win'):
        safe=text.replace("'", "")
        ps=("Add-Type -AssemblyName System.Speech; $s=New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            "$s.Rate=0; $s.Volume=100; $s.Speak('%s')" % safe)
        subprocess.run(['powershell','-NoProfile','-NonInteractive','-Command',ps],creationflags=0x08000000,
                       stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=20)
    elif sys.platform=='darwin': subprocess.run(['say',text],timeout=20)
    else:
        for cmd in ('espeak-ng','espeak','spd-say'):
            if shutil.which(cmd): subprocess.run([cmd,text],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=20); break

async def _make_voice(text, path):
    import edge_tts
    communicate=edge_tts.Communicate(text,VOICE,rate='+5%',pitch='-8Hz',volume='+10%')
    await communicate.save(path)

def _speak_neural(text):
    global _mixer_ready
    os.makedirs(VOICE_DIR,exist_ok=True)
    # Stable filename for repeated lines.
    import hashlib
    path=os.path.join(VOICE_DIR,hashlib.sha1(text.encode('utf-8')).hexdigest()+'.mp3')
    if not os.path.isfile(path): asyncio.run(_make_voice(text,path))
    import pygame
    if not _mixer_ready:
        pygame.mixer.init(); _mixer_ready=True
    pygame.mixer.music.load(path); pygame.mixer.music.play()
    while pygame.mixer.music.get_busy(): time.sleep(.08)

def _worker():
    while True:
        text=_speech_q.get()
        try:
            try: _speak_neural(text)
            except Exception as e:
                # Keep game usable if Edge TTS cannot connect or is not installed.
                if not getattr(_worker,'warned',False):
                    print('Neural voice unavailable; using system voice. Install: py -m pip install edge-tts pygame')
                    _worker.warned=True
                _fallback_say(text)
        except Exception: pass
        finally: _speech_q.task_done()

def speak(text):
    """Queue announcer speech without freezing the game window."""
    global _worker_started
    if not _worker_started:
        _worker_started=True
        threading.Thread(target=_worker,daemon=True).start()
    try: _speech_q.put_nowait(str(text))
    except queue.Full:
        try: _speech_q.get_nowait(); _speech_q.task_done(); _speech_q.put_nowait(str(text))
        except Exception: pass


if __name__=='__main__':
    print('Generating cannon, explosion and splash effects...')
    ensure_sounds()
    for n in NAMES:
        print('Playing:',n); play(n); time.sleep(1.8)
    print('Testing announcer...')
    speak('Arrr! Direct hit! Fire the cannons!')
    time.sleep(8)
    print('Test finished. If you want the neural voice, install edge-tts and pygame first.')
