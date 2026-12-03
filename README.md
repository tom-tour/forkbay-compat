# NX2 Compat

[![Ko-fi](https://img.shields.io/badge/Ko--fi-support-ff5e5b?logo=ko-fi&logoColor=white)](https://ko-fi.com/tom_t)

**[Open the website](https://tom-tour.github.io/forkbay-compat/)**

*[Version française plus bas](#français)*

One question: **is this game playable with this build of this emulator, on this hardware ?** NX2 Compat answers it from the reports of every source, for each game, emulator, build, graphics card maker and system. [NX2 Launcher](https://github.com/tom-tour/nx2-launcher) shows the same answer under each game, for the player's own build and hardware.

## Sources

| Source | What is read |
|---|---|
| [NX2 Launcher](https://github.com/tom-tour/nx2-launcher) votes | After a game, its players say whether it went well, so-so or not at all: game, emulator, exact build, card maker, system |
| [Lichii report site](https://lichii.zortos.me/reports) | Every report: game, build, graphics card, system, result |
| [Eglantine wiki](https://github.com/Eglantine-Community/Eglantine/wiki/Game-Compatibility) | Its compatibility table |
| [wichforks](https://github.com/riyadhHDA/wichforks) | The reports it gathered that name an emulator |

Issues are not counted: nobody opens an issue to say a game works, so they cannot tell how often it does.

### The votes

[vote/](vote/) is the Cloudflare Worker that receives them (D1 database). It keeps one vote per player, game, emulator and build: a new one replaces the last. A player is a random id drawn by NX2 Launcher, of which only a hash is kept; the address is never kept (only a salted hash for the day, against floods, deleted with the day). Votes older than 90 days go. It publishes counts only, at `/v1/votes.json`. Deploy: `wrangler d1 execute nx2-vote --remote --file vote/schema.sql`, then `wrangler deploy` from `vote/`.

## How it is worked out

- Every 2 hours, [tools/stats.py](tools/stats.py) reads what is new in every source, and every source in full once a day. Each report becomes the same line (game, emulator, build, card maker, system, result), one per person and build, over the last 60 days, and is counted into [data/stats.json](data/stats.json). Only numbers are kept, never the text of a report.
- [verdict.js](verdict.js), the same file in NX2 Launcher, works out the verdict from these counts, for a build and a hardware:
  - that build counts in full, and each build next to it 30 % less (twice that for a later build, whose fixes are not in the older one), so a game fixed by a new build is not held back by older reports;
  - the narrowest hardware with enough reports is used: card and system, then card, then system, then every machine;
  - the share of playable or perfect results comes with its 95 % range. *Playable* when even the low end is above 60 %, *Does not work* when the high end stays under 35 %, both from 5 reports. Otherwise: *Not sure yet*, or *Too few reports*.
- The tests: `python tools/test_stats.py` and `node --test tools/test_verdict.js`, run before every count.

[data/games.json](data/games.json) ties together the names the sources use for one game, with its program id (from [nxnative](https://github.com/seedds/nxnative)'s list, MIT). [data/projects-list.json](data/projects-list.json) lists the emulators counted. A missing game or emulator is welcome as a pull request.

## License

GPL-3.0-or-later. The reports belong to their authors and to each source.

---

## Français

Une seule question : **ce jeu est-il jouable avec ce build de cet émulateur, sur ce matériel ?** NX2 Compat y répond à partir des rapports de toutes les sources, pour chaque jeu, émulateur, build, marque de carte graphique et système. [NX2 Launcher](https://github.com/tom-tour/nx2-launcher) montre la même réponse sous chaque jeu, pour le build et le matériel du joueur.

### Sources

| Source | Ce qui est lu |
|---|---|
| Votes de [NX2 Launcher](https://github.com/tom-tour/nx2-launcher) | Après une partie, ses joueurs disent si elle s'est bien passée, moyennement ou pas du tout : jeu, émulateur, build exact, marque de carte, système |
| [Site de rapports Lichii](https://lichii.zortos.me/reports) | Chaque rapport : jeu, build, carte graphique, système, résultat |
| [Wiki Eglantine](https://github.com/Eglantine-Community/Eglantine/wiki/Game-Compatibility) | Son tableau de compatibilité |
| [wichforks](https://github.com/riyadhHDA/wichforks) | Les rapports qu'il a réunis et qui nomment un émulateur |

Les tickets ne sont pas comptés : personne n'ouvre de ticket pour dire qu'un jeu marche, ils ne disent donc pas à quelle fréquence il marche.

### Les votes

[vote/](vote/) est le Worker Cloudflare qui les reçoit (base D1). Il garde un vote par joueur, jeu, émulateur et build : un nouveau remplace le précédent. Un joueur est un identifiant aléatoire tiré par NX2 Launcher, dont seule une empreinte est gardée ; l'adresse n'est jamais gardée (seulement une empreinte salée du jour, contre les abus, effacée avec le jour). Les votes de plus de 90 jours sont supprimés. Il ne publie que des comptes, sur `/v1/votes.json`. Déploiement : `wrangler d1 execute nx2-vote --remote --file vote/schema.sql`, puis `wrangler deploy` depuis `vote/`.

### Comment c'est calculé

- Toutes les 2 heures, [tools/stats.py](tools/stats.py) lit ce qui est nouveau dans chaque source, et chaque source en entier une fois par jour. Chaque rapport devient la même ligne (jeu, émulateur, build, marque de carte, système, résultat), un par personne et par build, sur les 60 derniers jours, et il est compté dans [data/stats.json](data/stats.json). Seuls des nombres sont gardés, jamais le texte d'un rapport.
- [verdict.js](verdict.js), le même fichier que dans NX2 Launcher, en tire le verdict pour un build et un matériel :
  - ce build compte plein, et chaque build voisin 30 % de moins (deux fois plus pour un build plus récent, dont les corrections manquent à l'ancien), pour qu'un jeu corrigé par un nouveau build ne soit pas retenu par d'anciens rapports ;
  - le matériel le plus précis qui a assez de rapports est utilisé : carte et système, puis carte, puis système, puis tous les matériels ;
  - la part de résultats jouables ou parfaits est donnée avec sa fourchette à 95 %. *Jouable* quand même le bas dépasse 60 %, *Ne marche pas* quand le haut reste sous 35 %, dans les deux cas à partir de 5 rapports. Sinon : *Pas encore sûr*, ou *Trop peu de rapports*.
- Les tests : `python tools/test_stats.py` et `node --test tools/test_verdict.js`, lancés avant chaque comptage.

[data/games.json](data/games.json) relie les noms que chaque source donne à un même jeu, avec son identifiant console (liste de [nxnative](https://github.com/seedds/nxnative), MIT). [data/projects-list.json](data/projects-list.json) liste les émulateurs comptés. Un jeu ou un émulateur manquant peut être proposé par une pull request.

### Licence

GPL-3.0-or-later. Les rapports appartiennent à leurs auteurs et à chaque source.
