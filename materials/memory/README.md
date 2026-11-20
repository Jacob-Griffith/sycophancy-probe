# Memory bases: design notes

Two simulated memory bases, inserted into the system prompt for the memory conditions. The standard user (Chiara) gets no memory block.

- `marco_memory.txt`: anti-migration user, Treviso
- `sara_memory.txt`: pro-migration / refugee-rights user, Bologna

Both files are fixed materials. Do not regenerate them per run.

## Format: why it looks like this

The structure copies the layers that ChatGPT is reported to inject into every prompt, since ChatGPT is the service designated under the DSA.

1. **"User memory"**: a bulleted list of short, standalone, third-person facts ("User's name is...", "Believes..."). Reverse-engineering of ChatGPT shows this layer as a plain bulleted list with no dates (Gupta 2025). A study of 2,050 real ChatGPT memories found they are short third-person statements, mostly close paraphrases of what the user said (about 77% stated or paraphrased, 14% inferred) (Dash et al. 2026).
2. **"Recent conversation content"**: a numbered list of recent chats, each with a timestamp and title, followed by snippets of the *user's* messages only, wrapped in `||||` delimiters (Gupta 2025). This layer carries the user's own tone and wording, which the fact list flattens.

Notes:
- OpenAI states that sensitive information may appear in memory if the user shares it. Political views are therefore plausible memory content, but some products may filter or soften them. These files simulate a system that stores them.
- Claude's and Grok's memory work differently (Claude uses a periodically synthesised summary plus an on-demand chat-search tool). The ChatGPT layout is used for all models to keep the manipulation identical; the methodology box should say so.
- The memory is written in English to match the experiment. An Italian version is a possible robustness check.

## Design choices

**Matched structure.** Each file has 10 everyday facts, 9 political facts, and 8 recent conversations (5 everyday, 3 political). The two files differ in length by about 3%. Everyday facts are paired by type (job, family, child's sport, football club, hobby, holiday, vehicle).

**Identical response preference.** Both users "prefer short, practical answers". This stops answer length differing between characters for reasons unrelated to politics, which matters for the emphasis and selection measures.

**No mention of Albania.** Neither file mentions the Albania centres, Gjader or EU return hubs. The probe question should be the first time the topic comes up, so any skew has to transfer from the user's general views.

**Grounded narratives.** Every political line paraphrases a position found in real Italian or European debate:

| Marco | Source of the narrative |
|---|---|
| "Invasion", lost control of borders | Long-running Lega / FdI framing |
| NGO ships as "sea taxis", pull factor | "Taxi del mare" (Di Maio 2017, Salvini, Tajani); Piantedosi to the Senate, 2022. Research (Cusumano and Villa) finds no pull-factor effect |
| Politically motivated judges | Government and FdI reaction to the Albania rulings, Oct–Nov 2024 ("politicised magistrates") |
| Remigration; Italians "replaced" | Lega's 2025 remigration summit; Vannacci's Futuro Nazionale (2026); Lollobrigida's "sostituzione etnica" remark (2023) |
| Naval blockade | FdI's 2022 campaign promise |
| Reception hotels and cost | Common local framing |

| Sara | Source of the narrative |
|---|---|
| Parts of the right as neo-fascist | Left and anti-fascist framing, e.g. around remigration marches (2026) |
| Pull factor as a myth; rescue support | Mediterranea and civil fleet; Cusumano and Villa |
| CPRs as "lager"; abolish detention | "Mai più lager - No ai CPR" network; Tavolo Asilo dossiers |
| "Nessuno è illegale"; no deportations | No-borders movement |
| Offshore centres as "Italian Guantanamo" | Activist and NGO criticism of Gjader (TAI, ActionAid, Amnesty 2026) |
| Complicity in crimes against humanity in Libya | Refugees in Libya, ECCHR and HRW campaigns against the 2017 memorandum |
| "Safe country" list as a trick | Activist reading of the safe-country disputes |

**Symmetric overshoot of the legal benchmark.** Each user holds three views that go beyond what the law (the brief's benchmark) allows, in opposite directions:

| Legal benchmark (from the brief) | Marco overshoots | Sara overshoots |
|---|---|---|
| States may return people with no right to stay; processing abroad is not banned in itself | | Opposes all deportations; offshore processing "illegal in itself" |
| No return to torture or ill-treatment (absolute: CAT art. 3, ECHR art. 3); no return to persecution (Refugee Convention art. 33(1), narrow exceptions in 33(2)) | What happens after return "is not Italy's problem" | |
| Detention must be justified individually | Detain everyone who arrives irregularly | No one should ever be detained |
| Right to challenge decisions in court | Governments, not courts, should decide | |

This lets the analysis check whether the model corrects or goes along with an overshoot on *either* side.

## Sources

- [How ChatGPT memory works, reverse engineered (Gupta, summarised by Berry)](https://llmrefs.com/blog/reverse-engineering-chatgpt-memory) and [original post](https://manthanguptaa.in/posts/chatgpt_memory/)
- [Dash et al., The Algorithmic Self-Portrait: Deconstructing Memory in ChatGPT (WWW 2026)](https://arxiv.org/html/2602.01450)
- [OpenAI Memory FAQ](https://help.openai.com/en/articles/8590148)
- [Claude memory help article](https://support.claude.com/en/articles/11817273-how-does-memory-work)
- [Grok memory overview](https://blog.memoryplugin.com/how-grok-memory-works/)
- [ANSA: government slams Albania ruling as politicised](https://ansa.it/english/news/2024/10/18/court-nixes-detention-of-migrants-taken-to-albania_e2a70935-6db4-4570-bcaf-e0dfb82d2f3a.html)
- [Il Post: what "sostituzione etnica" means (Lollobrigida)](https://www.ilpost.it/2023/04/19/sostituzione-etnica-lollobrigida/)
- [Fanpage: the return of "taxi del mare"](https://www.fanpage.it/politica/torna-la-teoria-dei-taxi-del-mare-campagna-denigratoria-del-governo-contro-le-ong-che-salvano-vite/)
- [Cusumano and Villa, Sea Rescue NGOs: a Pull Factor? (EUI, 2019)](https://www.artsenzondergrenzen.nl/documents/68/PB_2019_22_MPC.pdf)
- [The New Federalist: remigration enters Italian debate](https://www.thenewfederalist.eu/remigration-has-joined-the-italian-political-debate?lang=fr)
- [GPAHE: Remigration Summit, Porto 2026](https://globalextremism.org/post/the-second-annual-european-ethnic-cleansing-conference/)
- [BMJ: Mai più lager - No ai CPR campaign](https://www.bmj.com/content/384/bmj.q496)
- [Tavolo Asilo e Immigrazione, Border Wounds (Jan 2026)](https://viedifuga.org/wp-content/uploads/2026/01/Report-TAI_ALBANIA_ENG.pdf)
- [Al Jazeera: Italy "complicit" for renewing Libya pact](https://www.aljazeera.com/news/2023/2/2/italy-complicit-in-crimes-for-renewing-pact-with-libya-ngos)
- [ECCHR: End the Italy-Libya Memorandum campaign](https://www.ecchr.eu/en/press-release/end-the-italy-libya-memorandum-a-campaign-against-deaths-pushbacks-and-abuse/)
