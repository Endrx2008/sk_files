# sk_files: SKAI per il file manager

Un plugin di [Skorpion OS](https://github.com/Endrx2008/skorpion_os) per **Nemo**, il file manager: ogni
finestra di Nemo ha una colonna **SKAI** a destra dell'elenco dei file: una chat che lavora sempre nella
cartella che la finestra mostra. Chiedi a parole e SKAI riordina, crea, cerca o elimina file lì, uno o
centinaia alla volta. *English: [README.md](README.md).*

Funziona su Debian e Arch, in ogni sessione di Skorpion (Cinnamon, i3, Hyprland): è parte di Nemo, non
una finestra separata. Gli altri file manager (pcmanfm, pcmanfm-qt, Thunar, Dolphin, Nautilus) non
possono ospitare un pannello laterale, per questo Skorpion usa Nemo.

## Versioni in Skorpion OS

Skorpion OS include sk_files, ma ogni ISO contiene la versione pronta nel momento in cui è stata creata,
quindi quella di questo repository può essere più recente. Gli aggiornamenti arrivano in Skorpion OS con
la versione successiva; puoi anche installare tu l'ultima release in qualsiasi momento, come spiegato
qui sotto.

## Installazione

```sh
sh install-deps.sh     # Nemo + nemo-python, GTK 3, requests, PyQt6, pdftotext, pkexec (apt o pacman)
sh install.sh          # collega l'estensione a Nemo, aggiunge "SKAI Files" al menu
nemo -q                # chiude Nemo; riaprilo e la colonna c'è
```

`sh install.sh --remove` la toglie di nuovo. Per tutti gli utenti: copia questa cartella in un posto di
root (es. `/usr/lib/sk_files`) e da lì esegui `sudo sh install.sh --system`.

Senza Nemo lo stesso pannello si apre in una finestra sua: `python3 main.py CARTELLA` (menu: **SKAI Files**).

## Il pannello

Ha l'aspetto del resto di Nemo (tema di sistema, chiaro o scuro); solo il nome SKAI è arancio Skorpion.

- **Intestazione**: la cartella che Nemo mostra. Quando apri un'altra cartella in Nemo il pannello la
  segue; il cambio si vede solo qui, mai nella chat.
- **Chat**: scrivi nel riquadro (Invio va a capo, **Ctrl+Invio** invia, come negli altri plugin
  SKAI): "metti le foto in una cartella", "fai una lista della spesa in spesa.md", "riassumi
  report.txt in riassunto.pdf", "dove ho scritto del budget?", "elimina i file .tmp". Dopo ogni
  risposta una riga attenuata dice cosa è successo davvero ("Done", "Did not happen" o "No files were
  changed").
- **Impostazioni** (pulsante menu nell'intestazione): cosa può fare SKAI, il modello in uso, New
  conversation.

Più passi stanno in una risposta sola e girano in ordine, ognuno usando quello che hanno fatto i
precedenti: "crea notes.md, mettilo in docs/ e rinomina old.txt" si fa in un colpo (fino a 3 azioni con
un modello piccolo, 5 medio, 10 grande).

SKAI lavora su file singoli o a gruppi: "tutti i `*.jpg` in `photos/`" è una sola azione, così anche un
modello piccolo riordina centinaia di file. Spostare più di 10 file insieme mostra l'elenco completo e
chiede prima; eliminare chiede sempre (un file o un gruppo); sostituire il contenuto di un file mostra il
testo vecchio e quello nuovo e chiede. **No** è sempre il predefinito.

SKAI può chiedere di aprire una sottocartella per lavorarci meglio: nella chat compare un pulsante
**Go to …**, e Nemo la apre solo se lo premi; poi SKAI continua il lavoro lì. Non può tornare su o
uscire: quello lo fai tu.

SKAI sa fare file `.txt`, `.md`, `.pdf`, `.odt`, `.html`, `.csv`, `.json` e ogni altro file di testo. PDF,
ODT e HTML li crea Qt dal Markdown in un processo a parte. File Word/Excel non li crea.

## Cosa può fare SKAI

| Impostazione | Spenta (predefinito) / Accesa |
|---|---|
| **Work in the subfolders too** | solo la cartella aperta / anche tutto quello che c'è sotto |
| **Read what is inside the files** | (accesa di default) SKAI legge dentro i file / vede solo i nomi |
| **See hidden files** | i nomi che iniziano con `.` sono invisibili a SKAI / visibili |
| **Delete files** | SKAI non può cancellare / può, sempre dopo una finestra Sì/No |
| **Search the web** | niente internet / SKAI può cercare su DuckDuckGo |

## Cartelle protette

SKAI non le vede e non le modifica finché non premi **Unlock…** e dai la password di root:

- tutto quello che è fuori dalla tua home;
- le cartelle e i file nascosti direttamente nella home (`~/.ssh`, `~/.config`, `~/.local`, `~/.bashrc` …);
- le cartelle con chiavi o password ovunque siano (`.ssh`, `.gnupg`, `keyrings`, `.mozilla` …).

I link vengono seguiti prima del controllo, quindi un link non aggira la regola. Lo sblocco avvia con
`pkexec` un piccolo programma di aiuto come root (una password per la sessione); **Lock again** o la
chiusura della finestra lo fermano. Nella sessione deve girare un agente polkit (Cinnamon ce l'ha; su i3 o
Hyprland va avviato).

## SKAI e la grandezza del modello

sk_files usa l'Ollama locale scritto in `~/.config/skorpion-suite/settings.json` (predefinito
`http://localhost:11434`). Il modello si sceglie solo in SKAI Manager (Alt + F9), sk_files non ha un
selettore di modello: si usa il modello di chat scelto se è installato; in automatico (o se il modello
scelto è stato rimosso) si usa il modello di chat installato con più parametri, e i modelli di embedding
non vengono mai usati. Se in SKAI Manager l'AI è spenta per sk_files, SKAI mostra "AI unavailable". La
scelta viene riletta a ogni richiesta. sk_files si elenca da solo in SKAI Manager quando Nemo lo carica.
Quanti dati passa al modello dipende dalla sua grandezza:

| Modello | Contesto | Elenco cartella | Testo di un file | Letture prima di agire | Azioni per risposta |
|---|---|---|---|---|---|
| piccolo (< 4B) | 4k | 40 nomi, 1 livello di sottocartelle | 1 500 caratteri | 1 | 3 |
| medio (4-10B) | 8k | 150 nomi, 2 livelli | 6 000 caratteri | 2 | 5 |
| grande (≥ 10B) | 16k | 400 nomi, 4 livelli | 12 000 caratteri | 3 | 10 |

I modelli piccoli ricevono istruzioni brevi con esempi; quelli medi e grandi tutte le azioni e possono
prima leggere, cercare o elencare, poi agire. SKAI risponde con azioni JSON che sk_files controlla ed
esegue da solo; la chat poi mostra cosa è stato fatto davvero e cosa no.

Se SKAI_ Memory è installata (arriva con il pacchetto `sk-notes`) sk_files legge quello che sanno le altre
app SKAI e registra ogni scambio nelle sue note (`plugins/sk_files`).

Le impostazioni (cosa può fare SKAI, la larghezza della colonna) sono in `~/.config/sk_files/settings.json`, il log in
`~/.cache/sk_files/sk_files.log`.

## Temi

Il pannello usa il tema GTK di sistema, come Nemo: se passi Nemo (o il desktop) a scuro o chiaro, il
pannello lo segue. Solo il nome SKAI tiene l'arancio Skorpion.

## File

| File | Cos'è |
|---|---|
| `nemo/sk_files_nemo.py` | l'estensione di Nemo: mette la colonna, le dice la cartella, apre la sottocartella con Go to |
| `sk_files/panel.py` | il pannello (GTK 3): intestazione, chat, impostazioni, blocco, approvazioni |
| `main.py` | lo stesso pannello in una finestra sua (senza Nemo) |
| `sk_files/agent.py` | un turno di SKAI: azioni JSON, controlli, giri di lettura |
| `sk_files/prompts.py` | cosa viene detto a SKAI, per grandezza del modello |
| `sk_files/budget.py` | i limiti di ogni grandezza di modello |
| `sk_files/fsops.py`, `render_helper.py` | file: regole, gruppi (`*.jpg`), lettura, scrittura, ricerca; PDF/ODT/HTML fatti da Qt in un processo a parte |
| `sk_files/guard.py`, `root_helper.py` | cartelle protette e programma di aiuto root |
| `sk_files/ollama.py`, `web.py`, `config.py`, `theme.py` | Ollama, DuckDuckGo, impostazioni, colori |
| `integration/`, `install.sh`, `install-deps.sh` | voce di menu, installazione, pacchetti |

## Licenza

GPL-3.0-or-later, vedi [LICENSE](LICENSE). © 2026 Enrico Miot (EndrX), fondatore e manutentore di Skorpion OS.
