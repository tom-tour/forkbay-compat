# NX2 Compat

[![Ko-fi](https://img.shields.io/badge/Ko--fi-support-ff5e5b?logo=ko-fi&logoColor=white)](https://ko-fi.com/tom_t)

**[Open the website](https://tom-tour.github.io/forkbay-compat/)**

*[Version française plus bas](#français)*

Switch 2 emulation moves every day, and the reports are spread across many places. NX2 Compat puts them side by side, game by game.

## Sources

| Source | What it gives |
|---|---|
| Players, here | Reports sent with the [report form](https://github.com/tom-tour/forkbay-compat/issues/new?template=report.yml), or from [NX2 Launcher](https://github.com/tom-tour/nx2-launcher) after a game |
| [Eglantine](https://github.com/Eglantine-Community/Eglantine) | Its game compatibility page, and its game issues |
| [Lichii](https://github.com/zortos293/Lichii) | Its game issues, and the reports of the [Lichii report site](https://lichii.zortos.me), counted |
| [wichforks](https://github.com/riyadhHDA/wichforks) | The guide's pick per game, and the reports it gathered |
| [nxnative](https://github.com/seedds/nxnative) | The games that run natively on Mac, iPhone and iPad |
| [Orchid](https://github.com/MythosOfs/Orchid), [Banana Native](https://git.eden-emu.dev/Wick3dPhant0m/BananaNative) and [PokeDinner](https://git.eden-emu.dev/Franseven/PokeDinner-a-Eglantine-Fork) | Their issues that name a game, counted as reported problems |
| [switch2e](https://switch2e.com) | A link to its page for each game. It lists projects from what their developers say, not from tests |
| Project activity, here | When the code and the builds of each emulator and native port last changed |

The other sources are read live by the visitor's browser when the page opens, and kept there for 15 minutes. Nothing from them is copied into this repository, only numbers counted from them. Every report links to where it comes from.

## How far to trust a result

No source is right every time, and an emulator changes every few days. So the site shows facts, not verdicts:

- **Results per emulator**, for each game: every 2 hours, [tools/stats.py](tools/stats.py) reads what is new in every source (and every source in full once a day), the Lichii report site included, keeps one report per person and build, and counts them per game, emulator and graphics card maker into [data/stats.json](data/stats.json). Only numbers are stored, never the text of a report. The share of playable or perfect results comes with its 95 % range. The page says *Reliable: playable* only when even the low end of that range is above 60 %, *Reliable: does not work* only when the high end stays under 35 %, both from 5 reports of the last 60 days. The latest builds of each emulator count most: each older build counts 30 % less than the one after it, so a game fixed by a new build is not held back by older reports. Otherwise it says there are not enough reports to conclude.
- **Project activity**: [tools/projects.py](tools/projects.py) reads every day, from each project's repository, when its code and its builds last changed, into [data/projects.json](data/projects.json). A project that changes often is not always better: it is only a fact to know. The list of projects is [data/projects-list.json](data/projects-list.json).
- **Native ports** (recompiled), which run one game without an emulator, are listed on the page of their game.
- A guide that has not changed for 3 weeks says so above its pick.

## Send a report

Use the [report form](https://github.com/tom-tour/forkbay-compat/issues/new?template=report.yml): game, emulator and build, result, graphics card, system. A GitHub account is needed. NX2 Launcher fills the form in for you after a game.

No links to games, keys or firmware: such reports are deleted.

## The games table

[data/games.json](data/games.json) ties together the names the sources use for one game, with its program id. Program ids come from [nxnative](https://github.com/seedds/nxnative)'s game list (MIT). A missing game or name is welcome as a pull request.

## License

GPL-3.0-or-later. The reports belong to their authors and to each source.

---

## Français

L'émulation Switch 2 bouge tous les jours, et les rapports sont éparpillés. NX2 Compat les met côte à côte, jeu par jeu.

### Sources

| Source | Ce qu'elle apporte |
|---|---|
| Les joueurs, ici | Les rapports envoyés avec le [formulaire](https://github.com/tom-tour/forkbay-compat/issues/new?template=report.yml), ou depuis [NX2 Launcher](https://github.com/tom-tour/nx2-launcher) après une partie |
| [Eglantine](https://github.com/Eglantine-Community/Eglantine) | Sa page de compatibilité et ses tickets par jeu |
| [Lichii](https://github.com/zortos293/Lichii) | Ses tickets par jeu, et les rapports du [site de rapports de Lichii](https://lichii.zortos.me), comptés |
| [wichforks](https://github.com/riyadhHDA/wichforks) | Le choix du guide pour chaque jeu, et les rapports qu'il a réunis |
| [nxnative](https://github.com/seedds/nxnative) | Les jeux qui tournent nativement sur Mac, iPhone et iPad |
| [Orchid](https://github.com/MythosOfs/Orchid), [Banana Native](https://git.eden-emu.dev/Wick3dPhant0m/BananaNative) et [PokeDinner](https://git.eden-emu.dev/Franseven/PokeDinner-a-Eglantine-Fork) | Leurs tickets qui nomment un jeu, comptés comme problèmes signalés |
| [switch2e](https://switch2e.com) | Un lien vers sa page pour chaque jeu. Il liste les projets d'après ce que disent leurs développeurs, pas d'après des tests |
| L'activité des projets, ici | Quand le code et les versions de chaque émulateur et portage natif ont changé pour la dernière fois |

Les autres sources sont lues en direct par le navigateur du visiteur à l'ouverture de la page, et gardées 15 minutes. Rien d'elles n'est recopié dans ce dépôt, seulement des nombres comptés à partir d'elles. Chaque rapport renvoie vers son origine.

### Quelle confiance accorder à un résultat

Aucune source n'a raison à chaque fois, et un émulateur change tous les quelques jours. Le site montre donc des faits, pas des verdicts :

- **Résultats par émulateur**, pour chaque jeu : toutes les 2 heures, [tools/stats.py](tools/stats.py) lit ce qui est nouveau dans chaque source (et chaque source en entier une fois par jour), site de rapports Lichii compris, garde un rapport par personne et par build, et les compte par jeu, émulateur et marque de carte graphique dans [data/stats.json](data/stats.json). Seuls les nombres sont gardés, jamais le texte d'un rapport. La part de résultats jouables ou parfaits est donnée avec sa fourchette à 95 %. La page n'écrit *Fiable : jouable* que si même le bas de cette fourchette dépasse 60 %, *Fiable : ne marche pas* que si le haut reste sous 35 %, dans les deux cas à partir de 5 rapports des 60 derniers jours. Les derniers builds de chaque émulateur comptent le plus : chaque build plus ancien compte 30 % de moins que le suivant, pour qu'un jeu corrigé par un nouveau build ne soit pas retenu par d'anciens rapports. Sinon, elle dit qu'il n'y a pas assez de rapports pour conclure.
- **Activité des projets** : [tools/projects.py](tools/projects.py) lit chaque jour, dans le dépôt de chaque projet, quand son code et ses versions ont changé pour la dernière fois, dans [data/projects.json](data/projects.json). Un projet qui change souvent n'est pas forcément meilleur : c'est seulement un fait à connaître. La liste des projets est [data/projects-list.json](data/projects-list.json).
- **Les portages natifs** (recompilés), qui font tourner un jeu sans émulateur, sont listés sur la page de leur jeu.
- Un guide qui n'a pas changé depuis 3 semaines le dit au-dessus de son choix.

### Envoyer un rapport

Remplis le [formulaire](https://github.com/tom-tour/forkbay-compat/issues/new?template=report.yml) : jeu, émulateur et version, résultat, carte graphique, système. Il faut un compte GitHub. NX2 Launcher remplit le formulaire pour toi après une partie.

Aucun lien vers des jeux, des clés ou du firmware : ces rapports sont supprimés.

### La table des jeux

[data/games.json](data/games.json) relie les noms que chaque source donne à un même jeu, avec son identifiant console. Les identifiants viennent de la liste de [nxnative](https://github.com/seedds/nxnative) (MIT). Un jeu ou un nom manquant peut être proposé par une pull request.

### Licence

GPL-3.0-or-later. Les rapports appartiennent à leurs auteurs et à chaque source.
