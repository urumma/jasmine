# Jasmine

Cruscotto desktop (PyQt6) con un robot a sinistra e due righe di riquadri a destra, dove metti le app che vuoi lanciare.
Si comanda anche a voce, offline: di' «Hey Jasmine, apri …».

## Cosa fa
- Riquadri per le app installate (tasto destro per cambiarle o toglierle, trascinali per spostarli).
- Un riquadro «Radio»: un clic accende la stazione, il tasto destro la cambia (Radio Capital, Rai Radio 2, Radio 105, Radio Deejay, Radio Monte Carlo).
- Comandi vocali: «Hey Jasmine, apri Brave», «metti radio deejay», «spegni la radio».
- Jasmine risponde a voce e gli occhi del robot diventano verdi mentre parla.
- Sfondo semitrasparente; la configurazione sta in `~/.config/cruscotto/config.json`.

## Requisiti
Linux con Python 3.12, PyQt6, `parecord` e `paplay` (PulseAudio/PipeWire), VLC (`cvlc`) per la radio.

## File da scaricare (non sono nel repository)
Mettili nella cartella di `cruscotto.py`:

| Cartella | Cosa | Dove |
| --- | --- | --- |
| `libs/` | Vosk (riconoscimento vocale) e le sue dipendenze `tqdm`, `srt` | wheel di `vosk` da pypi.org, scompattata qui |
| `modello/vosk-model-small-it-0.22/` | modello italiano di Vosk | alphacephei.com/vosk/models |
| `piper/` | binario Piper 2023.11.14-2 (`piper_linux_x86_64.tar.gz`) | github.com/rhasspy/piper/releases |
| `piper/voce/` | voce `it_IT-paola-medium` (`.onnx` e `.onnx.json`) | huggingface.co/rhasspy/piper-voices |

Nel file `.onnx.json` della voce vanno tolte le chiavi di `phoneme_id_map` lunghe più di un carattere, altrimenti questa versione di Piper non parte.
Senza Piper, Jasmine parla con la voce di speech-dispatcher (espeak).

## Avvio
```
python3 cruscotto.py
```
