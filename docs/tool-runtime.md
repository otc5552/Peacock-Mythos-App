# The tool runtime

A small model on a laptop is weak at tool calls. It picks the wrong tool from a long
list, fills arguments loosely, and does not notice when a tool refuses. The tool
runtime sits between the app and the local model server and changes one thing: the
model no longer writes a tool call freely. It answers one narrow, schema-constrained
question at a time, and the runtime checks the answer before anything runs.

Two models sit under it, each with its own job, and the runtime decides which one
answers. Nobody picks a model in the app: there is one model as far as the person is
concerned, and it is called Peacock Mythos. Which of the two wrote an answer is a
debug line, not a setting.

It is off until you ask for it: `llm.tool_mode = "runtime"` in `config/config.toml`,
or `PEACOCK_MYTHOS_LLM_TOOL_MODE=runtime`. The other modes (`auto`, `native`,
`prompt`) work as before.

## A turn, step by step

1. **Choose.** The runtime sends the tool names as a closed list and pins the reply to
   one field, `{"tool": "<name>"}` or `{"tool": ""}` for no tool. A name outside the
   list cannot be produced.
2. **Fill.** A second request carries that one tool's argument schema, so the reply is
   `{"tool": "<name>", "arguments": {...}}` and nothing else.
3. **Check.** The runtime validates the arguments against the same schema again. The
   constrained decoder cannot make a *wrong* value impossible, only a malformed one.
4. **Run.** The app runs the tool, through the Sentinel as always. A denied or failed
   call comes back as text the model reads.
5. **Retry or answer.** A bad call goes back to the model with the real error, up to
   `max_retries`. When there is nothing left to call, the model answers.

Every step writes one line to `logs/toolrt/<date>.jsonl`: the stage, the tool, the
attempt, the error code, the duration. Those lines are also the training data a later
LoRA would use.

## The one endpoint the phone talks to

The runtime serves an OpenAI-compatible chat endpoint on its own port
(`runtime_host:runtime_port`, `127.0.0.1:8787` by default):

- `GET /v1/models` lists **one** model, named `Peacock Mythos`. There is no picker
  because there is nothing to pick.
- `POST /v1/chat/completions` takes the messages the app already sends and answers in
  the standard shape. With `"stream": true` it answers in server-sent events, and the
  runtime's status lines ride in that same stream as a `peacock_status` field on an
  otherwise empty chunk, so there is no second channel to keep in sync.
- `GET /v1/files` lists what a turn produced: name, content type, size, and a `large`
  flag above 8 MB so the phone shows the size before it downloads anything.
  `GET /v1/files/<name>` fetches one, and a name can never resolve outside the store.

Everything behind that endpoint stays on the laptop: the router, the model swap, the
tool loop and the permission model. The phone sends a message and receives words, the
same way it would with any hosted chat API.

## Two models, one name

The general model is the one that is good at tool calls, and it keeps that job: chat,
the tools, the phone. The coding model is a mixture-of-experts model that is much
better at writing and reading code, and it gets the coding turns.

| The request | The model | The rule that matched |
| --- | --- | --- |
| a greeting, a question, anything with no code in it | general | `no code signal` |
| a fenced block tagged `python`, `ts`, `kotlin`… | coding | `a fenced python block` |
| `main.py`, `app.ts`, `build.gradle` named in the text | coding | `a code file name (.py)` |
| a traceback, `error TS…`, `npm ERR!`, a panic | coding | `an error dump (traceback (most recent call last))` |
| "refactor this", "صلح لي الدالة دي", "برمج" | coding | `a coding word (صلح)` |

The order is the whole design: first match wins, the matched rule is written to the
trace beside the decision, and the same request always takes the same path. `router.force`
in the config (`"general"` or `"code"`) overrides all of it, and a typo there fails at
startup instead of quietly answering with the wrong model. `router.enabled = false`
sends everything to the general model.

### The memory budget

16 GB of RAM does not hold both models at a working context. The general model is
about 9.5 GB resident with its KV cache at 32K, the coding model about 9 GB: 18.5 GB
together, which does not fit. So the runtime keeps **one** model loaded:

- nothing is loaded at boot. The first turn loads what it needs, so a laptop that is on
  and idle is not holding eight gigabytes;
- a turn that needs the other model stops the loaded one first, then starts the one it
  needs, and the turn waits for the health check before it sends anything. That swap
  costs tens of seconds, once, and it is the honest price of the memory;
- two turns that want two different models do not race: the swap holds a lock, so the
  machine swaps once instead of thrashing between two loads;
- `one_model_at_a_time = false` keeps both up on a machine with the memory. It is still
  ignored when `ram_budget_gb` says the two do not fit, because the flag is a wish and
  the budget is the machine. The About screen shows which plan is in force.

While a swap happens the phone shows one line, "بجهز الموديل", and never a model name.

## The config file

One file holds every setting: `config/toolrt.json` (copy `config/toolrt.example.json`),
or `%ProgramData%\Mythos\toolrt.json` on Windows, or the path in
`PEACOCK_MYTHOS_TOOLRT_CONFIG`. Nothing is kept in memory between runs, so a reboot
reads the same file and comes back the same.

| Setting | What it does |
| --- | --- |
| `model_name` | The one name the app shows: `Peacock Mythos` |
| `base_model`, `license`, `code.*` | The attribution under it, and the coding model's own file, port and flags |
| `models_dir` | Where pulled model files live (default: `%ProgramData%\Mythos\models` on Windows, `~/.peacock-mythos/models` elsewhere) |
| `router.*` | How a request picks a model, and the words and file types it looks for |
| `one_model_at_a_time`, `ram_budget_gb`, `load_timeout` | The memory plan: one model at a time, the budget it must respect, and how long a load may take |
| `base_url`, `api_key` | The local llama-server the runtime talks to |
| `model_path`, `ctx_size`, `kv_cache_type` | What the supervisor starts, and how |
| `max_retries`, `max_steps`, `tool_limit` | How hard it tries, and how long the tool list may be |
| `few_shot_per_tool` | Examples per tool in the prompt, one by default |
| `deny_tools` | Tools that need an approval whatever the app says |
| `log_dir`, `log_prompts` | Where the trace goes, and whether prompts are kept in it |
| `autostart`, `service_name` | How the stack comes back after a reboot |

Leave `kv_cache_type` at `f16`. llama.cpp's own documentation warns that heavy KV
quantization degrades tool calling, which is the one thing this runtime exists to fix.

## Running it

```sh
python -m peacock_mythos.toolrt check          # config, attribution, router, server, one real call
python -m peacock_mythos.toolrt serve          # the service: the two models under one host
python -m peacock_mythos.toolrt show           # the effective config and where it lives
python -m peacock_mythos.toolrt init           # write the file with the defaults
python -m peacock_mythos.toolrt models list    # what is on the disk, what is missing
python -m peacock_mythos.toolrt models pull    # download what is missing, resumable, with progress
python -m peacock_mythos.toolrt models check   # is each file right, and is it answering
```

`models pull` fetches from the publisher's own repository, resumes where a stopped
pull left off, prints how far along it is about once a second, and checks the size
before it renames the file into place. A pull that dies halfway leaves a `.part` file
and the previous good model untouched, never a truncated file the runtime would load.

`check` is the one to run on a new machine. It proves the config round-trips, prints
the exact server command, asks the server's health endpoint, and makes one constrained
call so the path is exercised rather than described. `--offline` skips the parts that
need the model.

## Coming back after a reboot

On Windows the recommended install is one service, started before anyone signs in:

```powershell
.\scripts\windows\install-toolrt-service.ps1
```

It uses NSSM to run `python -m peacock_mythos.toolrt serve` with `AppExit Default
Restart`, so a crash comes back on its own. Inside it the host loads nothing until a
turn needs a model, and if the loaded model's server dies it is started again. Task
Scheduler at logon and the Startup folder both need someone to sign in, and neither
restarts a crashed process, which is why they are not the default.

Pull the model files before the first turn, or that turn waits for a download:
`python -m peacock_mythos.toolrt models pull`, which fetches both and can be stopped
and resumed.

**If the GPU is not reachable from the service.** A service runs in session 0. CUDA
normally works there, but on a laptop with two graphics adapters it may not. Run the
same script with `-Mode fallback`: the same supervisor as a logon task, inside your
own session, where the card always is. If the model loads slowly or the server log
says it found no device, that is the sign to switch.

## What the phone shows

The phone already receives the run's cards over the hub. The runtime adds one: a
`status` line for what the model is doing between two tool cards, in Arabic, such as
«بختار أداة», «بكتب مدخلات files», or «بصحح مدخلات files (2)». A swap between the two
models says «بجهز الموديل». None of these lines names a model, because to the person
there is only one.
While a tool is running it becomes that card's title; otherwise it is a single line
that updates in place. The tool's name, its result and its duration are the existing
tool cards, unchanged.

Because the phone reaches the computer through the relay over Tailscale, the laptop
being locked does not stop any of it: the service runs outside the login session, and
the hub socket reconnects when the machine comes back.

## The tools it ships

| Tool | What it does | Permission |
| --- | --- | --- |
| `web_fetch` | Reads one public page as text, with the app's SSRF guard | read |
| `web_search` | Finds pages when you have no address | read |
| `project_search` | Searches his own project folders on this machine, offline | read |
| `browser_read` | Opens a page in the app's own browser, for pages that need JavaScript | read |
| `browser_act` | Clicks, types, presses | approval, every time |
| `github_search`, `github_file` | Reads code and files | read |
| `github_issue` | Opens an issue | approval, every time |
| `gmail_search`, `gmail_read` | Reads mail, with one-time codes and reset links removed | read |
| `gmail_send` | Sends as him | approval, every time |
| `khamsat_search` | Reads listings | read |
| `khamsat_bid` | Prepares a bid on a paid job | approval, every time |

Every tool has a policy in `peacock_mythos/toolrt/permissions.py`. `deny_tools` always
wins, an empty `allow_tools` means the whole catalogue, a non-empty one is an allowlist,
and `approve_tools` adds tools that must ask even if the policy does not. A refusal is
written as final ("do not try it again"), because a small model retries a refusal that
sounds temporary.

Credentials are `{{vault:NAME}}` placeholders in `toolrt.json`, resolved when the tool
runs. They never enter the prompt, the log or the trace. A tool whose credential is
missing answers with what is missing instead of failing silently.

## The knowledge pack

`peacock_mythos/toolrt/knowledge/` holds one page per tool: when to use it, the exact
inputs, what is allowed and refused, how it fails and how to recover, and two or three
worked examples. Before the model chooses a tool, the runtime retrieves the few
sections that match the request (BM25 over the pages, Arabic included) and puts them in
the prompt, so the model reads the exact argument names for the tools that fit instead
of the whole catalogue.

Editing a page is enough to change how the model uses that tool. The index is rebuilt
from the files, needs no model and no network, and can be saved with
`KnowledgeIndex.save()` for a faster start.

## A second browser, signed in by him

Some sites need a session that belongs to him: Facebook, WhatsApp Web, Instagram. The
honest way to give the runtime one is a **second browser with its own profile**, which
he signs into himself, once, by hand. No password passes through the runtime, no cookie
is imported, and nothing is shared with the browser he uses every day.

```sh
python -m peacock_mythos.toolrt browser sign-in   # opens it, he signs in, nothing automated
python -m peacock_mythos.toolrt browser status    # is it up, on which profile, since when
python -m peacock_mythos.toolrt browser stop      # the kill switch
```

Two rules are in the code, not just here:

- **Never his main profile.** The profile lives in its own folder (`browser_profile_dir`,
  beside the logs by default). Before anything opens, the runtime resolves that path and
  refuses to start if it is, or sits inside, the default profile of Edge, Chrome,
  Chromium or Firefox on this machine. Driving his main profile would expose every
  account already signed in there, so that case is an error, not a warning.
- **He can always stop it.** `browser status` reads a state file with the browser's
  process id and profile, and `browser stop` closes the browser and clears it. A browser
  holding his sessions is never something he cannot see or switch off.

The browser is reached through the same `browser_read` and `browser_act` tools as
before, so the phone still asks and the laptop acts, and acting still needs an approval
every time.

## Offline: the same WiFi

Tailscale reaches the computer from anywhere, but it needs the internet. When the
uplink is down and the phone is on the same network, the computer announces itself:

- a UDP beacon on port 8790 every few seconds, carrying the service name, the
  computer's name and the port it answers on;
- a turn endpoint on port 8791 (`POST /turn`) that takes the request and returns the
  answer with the tool calls it made.

The endpoint refuses every request without its token (`lan_token`, or `runtime_token`
if that is the one set), so it is never an open port on a shared network. On the phone,
`LanLink` listens for the beacon and sends the turn directly when the relay call fails;
the relay's own error is kept if the local path fails too, because it says more about
why.

## The name and the licence

`model_name` is what the app shows: `Peacock Mythos`, one name for the whole runtime.
The two models under it are attribution, not branding: Gemma 4 12B from Google
DeepMind for the general model, Mellum2.1 12B-A2.5B Thinking from JetBrains for the
coding one, both under Apache 2.0. The About screen reads `base_model`, `license` and
`code.*` from this same file, so the notice has one home, and the conversation never
names either model.

Apache 2.0 allows the rename and redistribution; it still asks for the licence text,
a note on modified files, and the original notices, and it grants no rights to either
company's name, so nothing should suggest Google or JetBrains endorses the app.

## What it cannot fix

The runtime fixes the shape of a call, not the judgement behind it. A vague request
still gets a guess. A ten step plan still needs a bigger model or a plan written out.
Long context is still weak (43.4% on MRCR v2 at 128K), so retrieval is not optional.
And every step is a full request, so a tool call with one retry costs three of them.
