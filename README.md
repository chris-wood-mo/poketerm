<div align="center">

<img src="assets/logo.svg" alt="poketerm" width="560">

**Catch Pokémon every time you open a terminal, and collect them in a Pokédex.**

[![Latest release](https://img.shields.io/github/v/release/chris-wood-mo/poketerm?include_prereleases&label=release)](https://github.com/chris-wood-mo/poketerm/releases)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Platforms](https://img.shields.io/badge/platform-macOS%20%7C%20Linux-lightgrey)
![Shell](https://img.shields.io/badge/shell-zsh-89e051)
[![Ko-fi](https://img.shields.io/badge/Ko--fi-buy%20me%20a%20coffee-FF5E5B?logo=ko-fi&logoColor=white)](https://ko-fi.com/chriswood96426)

</div>

https://github.com/user-attachments/assets/fb54fbe9-4d40-40c5-a7e5-8013325ae1d0

Every new terminal catches a random Pokémon, sometimes a rare shiny, and draws its sprite. Your catches build up in a Pokédex drawn in the terminal as a handheld device. From there you can trade with friends on your network, look back through every Pokémon's story, and level up your trainer.

## Contents

- [Features](#features)
- [Requirements](#requirements)
- [Installation](#installation)
- [Usage](#usage)
- [Trading](#trading)
- [Battles](#battles)
- [Your Pokémon's stories](#your-pokémons-stories)
- [Catch history](#catch-history)
- [Daily challenges](#daily-challenges)
- [Settings](#settings)
- [Moving to a new computer](#moving-to-a-new-computer)
- [Achievements](#achievements)
- [Updating](#updating)
- [Uninstalling](#uninstalling)
- [Troubleshooting](#troubleshooting)
- [Development](#development)
- [Credits](#credits)
- [Support poketerm](#support-poketerm)

## Features

- **A catch in every terminal.** Every new terminal catches a random Pokémon from Generations 1-8 (905 in all), with a 1 in 4,096 chance of a shiny, rising to 1 in 50 once you've caught every Pokémon in that Pokémon's generation. As in the games, evolved Pokémon are rarer than first forms, and legendaries rarer still, in every generation: compared with a first form like Rattata, a second form like Raticate is 4 times less likely to turn up, a final form like Dragonite 12 times less, a legendary 20 times less and a mythical 60 times less. About 1 catch in 5 is an evolved Pokémon, 1 in 55 a fully evolved one, and 1 in 170 a legendary.
- **A handheld Pokédex.** Browse your collection on a Pokédex drawn in the terminal. It adapts to split and narrow windows, and you can search by name or number.
- **Local trading.** Swap Pokémon with trainers on the same network. Trades are encrypted, both sides confirm them, and they can never duplicate or lose a Pokémon.
- **Battles.** Battle friends on your network, practise against the computer, and work through Kanto's 8 gyms and the Elite Four. Battles follow the games' rules: abilities, weather, held items, every move's own effect. Your Pokémon level up from 1 to 100, learn new moves and evolve as they grow, and you win items like Potions, Revives and, very rarely, evolution stones.
- **Every Pokémon has a story.** Each one keeps its catch date, nature, catch number and trainer history. You can give it a nickname or mark it as a favourite.
- **A trainer profile.** Earn XP, level up, keep a daily streak, and unlock 62 achievements, some of them hidden.
- **Catch history.** See your first, latest and rarest catch, your busiest day, and when in the day you catch.
- **Daily challenges.** Three new challenges every day, such as "Catch 3 Water-type Pokémon", for bonus XP.
- **A settings page.** Choose which generations you catch from, and turn system details, animations and update checks on or off.
- **Easy to keep.** One command updates poketerm and keeps a backup of your progress. One file moves everything to a new computer.

## Requirements

| | |
|---|---|
| **OS** | macOS (Apple Silicon or Intel) or Linux (x86-64 or ARM) |
| **Shell** | zsh |
| **Tools** | `curl` and `git` |
| **Optional** | [fastfetch](https://github.com/fastfetch-cli/fastfetch) (or neofetch) to show system details beside each catch |

The installer sets up everything else, including poketerm's own Python (see [poketerm's own Python](#poketerms-own-python)).

### Terminals

poketerm runs in any terminal with UTF-8 and 256 colours. The Pokédex fits itself to your window. At 100 columns by 40 rows or more you get the full two-half Pokédex. In smaller windows, such as the 80×24 most terminals open at, it switches to a slimmer Pokédex with its keys beside the screen.

**Seeing the slim Pokédex in a big window?** Your terminal's font is too large for the full one to fit. Make the font a little smaller: <kbd>Cmd</kbd>+<kbd>-</kbd> in most macOS terminals, <kbd>Ctrl</kbd>+<kbd>-</kbd> in most Linux terminals and in Ratty.

It has been tested in:

| Terminal | Tested on |
|---|---|
| iTerm2 | macOS |
| Ghostty | Linux |
| kitty | Linux |
| WezTerm | Linux |
| Alacritty | Linux |
| GNOME Terminal | Linux |
| Konsole | Linux |
| Xfce Terminal | Linux |
| xterm | Linux |
| Ratty | macOS, Linux |

## Installation

```bash
git clone https://github.com/chris-wood-mo/poketerm.git
cd poketerm
./install.sh
source ~/.zshrc
```

That's it. Open a new terminal to catch your first Pokémon. The first time, poketerm asks for your trainer name, region and home town.

To catch only from certain generations, add `--gen` (you can change this later in [Settings](#settings)):

```bash
./install.sh --gen 1      # Generation 1 only
./install.sh --gen 2-5    # Generations 2 to 5
```

### poketerm's own Python

poketerm brings its own Python, so it behaves the same on every machine whatever Python (if any) your system has.

- **What gets downloaded:** the installer downloads it once: Python 3.14 from [python-build-standalone](https://github.com/astral-sh/python-build-standalone), about 27-37 MB, into `~/.local/share/poketerm-python`.
- **Trading's encryption:** the encryption package trading uses ([cryptography](https://cryptography.io)) comes with it.
- **Checked downloads:** every download is checked against a SHA256 hash pinned in `install.sh`, and anything that doesn't match is rejected.
- **Separate from your own Python:** nothing you install with pip affects it.

On systems it isn't built for (such as 32-bit or Alpine Linux), poketerm uses your system's `python3` instead. Trading then also needs Python 3 with TLS 1.3 and the `openssl` command.

## Usage

poketerm runs by itself every time you open a terminal. Open the Pokédex with:

```bash
pokedex           # open the Pokédex
pokedex 3         # open it at Generation 3
```

### Pokédex keys

| Key | Action |
|---|---|
| `↑` `↓` | Move through the list |
| `←` `→` | Previous / next page |
| `Enter` | Open the selected Pokémon's entry |
| `/` | Search by name or number in every generation, e.g. `pika`, `mr mime` or `150` |
| `1`–`8` | Switch to that generation's Pokédex |
| `p` | Trainer profile |
| `h` | [Catch history](#catch-history) |
| `a` | Achievements |
| `t` | [Trading](#trading) |
| `b` | [Battles](#battles) |
| `s` | [Settings](#settings) |
| `q` | Quit |

### Commands

| Command | Description |
|---|---|
| `poketerm` | Catch a Pokémon now (also happens on every new terminal) |
| `poketerm --gen 1` / `--gen 2-5` | Catch from specific generations for this run only |
| `poketerm --update` | Update to the latest version ([more](#updating)) |
| `poketerm --export` / `--import FILE` | Move to a new computer ([more](#moving-to-a-new-computer)) |
| `poketerm --remove NAME` | Remove a Pokémon you added to the Pokédex by hand |
| `poketerm --fix-pokedex` | Accept a hand-edited Pokédex file |
| `poketerm --version` | Show the installed version |
| `poketerm --help` / `pokedex --help` | Show all options |

## Trading

Swap Pokémon with a friend on the same network.

1. You both open the Pokédex and press `t`. The trade page lists **trainers nearby**.
2. Choose your friend and press `Enter` to invite them.
3. **Check that the 6-digit pairing code matches on both screens.** Your friend then presses `y` to accept.
4. Each of you chooses a Pokémon to give and presses `Enter`. Press `/` to search your Pokémon. If you have several of that Pokémon, you pick which one: each shows its nature and catch date.
5. When you're both happy, you each press `y` to confirm. Your Pokémon leaves in its Poké Ball and the new one arrives in another.

Good to know:

- **Limit:** you can make **5 trades a day**.
- **What you can trade:** Pokémon you caught yourself. ♥ Favourites, and Pokémon you got in a trade, stay with you, so they aren't listed. Shiny Pokémon stay shiny.
- **Visibility:** only trainers with their trade page open can be seen. Close it and you're invisible.
- **Friend not listed:** press `c` and type the address shown on their trade page.
- **On macOS:** allow your terminal app under **System Settings → Privacy & Security → Local Network**. If asked, let Python accept incoming connections.
- **Dropped connections:** if the connection drops at the last moment, nothing is lost. The trade finishes the next time you're both on the trade page.

## Battles

Open the Pokédex and press `b`:

| Option | What it is |
|---|---|
| **Battle a trainer nearby** | Battle a friend on the same network, found just like for trading |
| **Practice** | Battle the computer: a random team, or a team of one type (e.g. a Water or Rock team) |
| **Gyms & Elite Four** | 8 gyms, then the Elite Four |
| **Your bag** | The items you've won |

### How battles work

- **Your team.** Choose 3 or 6 of your own Pokémon, highest levels listed first. Press `/` to search.
- **Turns.** Each turn, choose one of your Pokémon's four moves (`1`-`4`), switch Pokémon (`s`) or use an item (`i`). Moves go in order of priority (Quick Attack first), then Speed. Type matchups, critical hits, accuracy, status conditions (paralysis, burns, sleep...) and stat changes all work as in the games, using the games' damage formula.
- **Every move does what it does in the games.** Protect blocks an attack (King's Shield and Spiky Shield punish one that touches them). Fly, Dig, Solar Beam and the like take two turns; Hyper Beam needs a turn to recharge. Outrage and Thrash go on for 2-3 turns and leave the user confused; Rollout grows stronger each turn. U-turn and Baton Pass switch the user out straight away (Baton Pass hands on its stat changes), and Roar drags out another Pokémon. Status moves work too: Stealth Rock, Spikes and Toxic Spikes hurt Pokémon as they come in, Reflect and Light Screen halve damage for five turns, and Taunt, Encore, Substitute, Trick Room, Perish Song, Wish, Transform, Metronome and the rest all do their own thing. Moves whose power changes work it out the games' way: Low Kick by weight, Eruption by HP, Hex doubling against a status condition, Knock Off knocking away a held item. Moves that need a partner, as in double battles, fail.
- **Abilities.** Every Pokémon has one of its species' abilities, as in the games, shown on its Pokédex page. They work in battle: Intimidate lowers the other Pokémon's Attack as it comes out, Levitate dodges Ground moves, Water Absorb heals from Water moves, Static may paralyse a Pokémon that touches it, Sturdy survives any hit from full HP, Speed Boost, Huge Power, Guts, Swift Swim and many more.
- **Weather and terrain.** Rain powers up Water moves and weakens Fire ones; harsh sunlight the reverse, and Solar Beam needs no charging. A sandstorm or hail hurts every Pokémon not immune to it. Each lasts five turns, and Drizzle, Drought and Sand Stream bring it as their Pokémon comes out. The weather and terrain show on the battle screen.
- **Held items.** Give a Pokémon an item to hold from your bag, or from its Pokédex page (`i`). Leftovers restore a little HP every turn; a Sitrus or Oran Berry heals at half HP and a Lum Berry cures a status condition, each once, and a berry it eats is gone after the battle. King's Rock may make the target flinch, Metal Coat powers up Steel moves.
- **Levels.** A Pokémon you catch starts at Level 1, or at the level it evolves at if it's an evolved one (Ivysaur 16, Dragonite 55), but never above what your gym badges allow, as in the games: Level 10 with no badges, 30 with 2, 50 with 4, 70 with 6, and no limit with all 8.
- **Legendaries and obedience.** Legendary and mythical Pokémon are caught at Level 55, as in the games, but they only obey you in battle once your badges allow their level (the same levels: a Level 55 needs 6 badges). The same goes for Pokémon you get in trades, as in the games; Pokémon you catch yourself always obey. Until then they often won't do as they're told: they loaf around, take a nap, use a different move or hurt themselves. The team picker and the Pokémon's Pokédex page tell you when one won't obey yet. It gains experience from battles, up to Level 100. Each species levels at its own rate (from PokéAPI), and each level takes more experience than the last. Higher levels mean more HP, stronger stats and more damage.
- **IVs.** Every Pokémon you catch gets its own hidden IVs (0-31 for each stat), as in the games, so no two are quite the same. Its Pokédex page shows them in a column beside the species' base stats, coloured like the stat gauges (★ marks a perfect 31), with their total under them (the best possible is 186). The games' judge sums them up: Decent, Above average, Relatively superior or Outstanding. Pokémon caught before IVs existed get their own random IVs too, so perfect ones stay rare. IVs raise a Pokémon's real stats in battle with the games' formula (a 31 is worth about 31 more points at Level 100 than a 0) and decide the type of its Hidden Power (Fire, Ice, Dark...).
- **Evolution.** Pokémon evolve the ways they do in the games: "What? Bulbasaur is evolving!". Press `b` to stop it; it will try again next time. Most evolve when they level up (in a battle, or with a Rare Candy), at their evolution level or when they're friendly enough (Pichu, Eevee into Espeon by day), some only at night, while holding an item, or knowing a move. Others need an evolution stone, used from your bag (a Thunder Stone for Pikachu), or a trade, some while holding an item (Onix with a Metal Coat becomes Steelix). An Everstone stops a Pokémon evolving. It keeps its nickname, nature, IVs, ability, moves and story, learns its new form's moves, and the new species is added to your Pokédex. Only a few that need something poketerm doesn't have (turning the device upside down, a special place) can't evolve.
- **Gender and friendship.** Pokémon are male or female (♂/♀) in the same proportions as the games, or neither. Friendship grows as a Pokémon levels up and battles Gym Leaders and the Elite Four, and drops a little when it faints. Its Pokédex page shows it as five hearts, with the words the games' friendship checker uses.
- **Moves.** A Pokémon starts with its base moves and learns more as it levels up, exactly the moves it learns in the games. Against the computer it learns a new move straight away, as in the games; if it already knows four, you choose one to forget, or keep the moves it has.
- **Experience and EVs.** The Pokémon that battled share the experience; the rest of your team get half, as with the games' Exp. Share. Every Pokémon you beat also gives your team its EVs (Magikarp gives Speed, Machop Attack), up to the games' limits, which make its stats grow a little more as it levels up.
- **After a battle.** You see the result and the experience each Pokémon earned, learn any new moves, and your team is healed.
- **Rewards.** Battles earn trainer XP (a loss a little, a win much more) and a battle record on your profile. Only your first 10 battles each day earn XP. Forfeiting (`f`) earns none, and still counts as one of the 10. Leaving a battle before it ends (Ctrl+C, closing the window) counts as a loss, just like forfeiting, and leaving an Elite Four battle sends your challenge back to Lorelei.

### Items

Every win finds an item, two for a gym and three for the Elite Four. Use them in battle with `i`; using one takes your turn.

| Item | Effect | Chance per win |
|---|---|---|
| Potion | Restores 20 HP | 40% |
| Super Potion | Restores 60 HP | 18% |
| Full Heal | Cures any status condition | 12% |
| X Attack, X Defense, X Sp. Atk, X Sp. Def, X Speed | Raises that stat by 2 stages | 2% each |
| Revive | Revives a fainted Pokémon with half its HP | 8% |
| Hyper Potion | Restores 120 HP | 7% |
| Max Potion | Fully restores HP | 3% |
| Max Revive | Revives a fainted Pokémon with full HP | 1.39% |
| Full Restore | Fully restores HP and cures status | 0.6% |
| Rare Candy | Raises a Pokémon by one level (use it from your bag) | 0.01% |

Rarer finds, used from your bag (`b`, then **Your bag**):

| Item | Effect | Chance per item found |
|---|---|---|
| Fire, Water, Thunder, Leaf, Moon, Sun, Shiny, Dusk, Dawn and Ice Stones | Make certain Pokémon evolve | 0.05% each (any stone: about 1 in 200) |
| Tart Apple, Sweet Apple, Cracked Pot, Scroll of Darkness | Make Applin, Sinistea or Kubfu evolve | 0.03% each |
| Metal Coat, King's Rock, Dragon Scale, Up-Grade and the other evolution items | Held: make certain Pokémon evolve when traded or levelled up | 0.03% each |
| Everstone | Held: stops the holder evolving | 0.1% |
| Leftovers | Held: restores 1/16 of its HP every turn | 0.1% |
| Lum Berry, Sitrus Berry, Oran Berry | Held: cures a status condition, or heals at half HP, once | 0.5%, 0.8%, 1.5% |

### Gyms and the Elite Four

The gym leaders and Elite Four are Kanto's, with their real teams from Pokémon Red and Blue: Brock's Onix, Misty's Starmie, Lance's Dragonite and the rest. The Gym Leaders' Pokémon know their moves from FireRed and LeafGreen, so each ace has its leader's signature TM (Brock's Rock Tomb, Misty's Water Pulse, Giovanni's Earthquake), and the leaders use the same items in battle (Misty's Super Potion, Koga's Hyper Potions and Full Heal). Beat one to earn their badge and open the next.

| | Leader | Type | Badge |
|---|---|---|---|
| Gym 1 | Brock | Rock | Boulder Badge |
| Gym 2 | Misty | Water | Cascade Badge |
| Gym 3 | Lt. Surge | Electric | Thunder Badge |
| Gym 4 | Erika | Grass | Rainbow Badge |
| Gym 5 | Koga | Poison | Soul Badge |
| Gym 6 | Sabrina | Psychic | Marsh Badge |
| Gym 7 | Blaine | Fire | Volcano Badge |
| Gym 8 | Giovanni | Ground | Earth Badge |
| Elite Four | Lorelei, Bruno, Agatha, Lance | Ice, Fighting, Ghost, Dragon | |

Your badges and Elite Four progress are shown on your trainer profile (`p`), like the Trainer Card in the games.

**The Elite Four** are one challenge, as in the games: beat all four in a row to become Champion. Lose to any of them and you start again from Lorelei, so level up your team in other battles first. Your team is then inducted into the **Hall of Fame** (each Pokémon in turn, then "Welcome to the HALL OF FAME!"), and every Pokémon in it earns the gold **★ Champion Ribbon ★**. Ribbons stay on a Pokémon for life, show on its Pokédex page, and go with it if you trade it.

Their Pokémon have the IVs they have in FireRed and LeafGreen: 0 for every Gym Leader's, 30 for the Elite Four's and perfect 31s for their rematch teams. Practice opponents have 0s, like most trainers' in those games.

Each Elite Four member carries two Full Restores, as in FireRed and LeafGreen, and uses one when their Pokémon is in danger. Once you're Champion, press `r` (Rematch) on the gyms page to challenge the Elite Four again. Each run is harder: from the second, they use their FireRed/LeafGreen rematch teams at Level 100, and from the third they carry one more Full Restore each time (up to four). Becoming Champion again earns your team another ribbon. Press `h` (Champions) on the gyms page to see every team in the Hall of Fame.

Each one is tougher than the last. You bring 3 Pokémon against leaders with up to 3, and 6 against the rest. Train your team before you take on the Elite Four.

### Battling a friend

Both open the battle page (`b`, then `1`). Choose your friend, pick 3 or 6, and check the pairing code matches. Battles are fair even though each computer runs the battle itself:

- **Hidden choices.** Teams and each turn's choices are sealed before they're revealed, so neither of you can react to the other's choice.
- **Fair luck.** Each turn's luck (critical hits, misses) comes from both of you, so neither can predict it.
- **Kept in step.** Both computers check after every turn that they agree on the battle. Each Pokémon's ability, held item, EVs and friendship travel with your team, checked by the other computer (only an ability its species can have, and so on), and both of you need the same version of poketerm's battle rules.
- **Leaving counts.** Leaving or disconnecting mid-battle counts as a loss.

## Your Pokémon's stories

Every Pokémon you catch is remembered individually. Open one in the Pokédex and use `←` `→` to step through each one you have. Press `s` to switch between normal and shiny.

- **Caught:** the date and time, e.g. *25 Nov 2026, 9:41pm (evening)*
- **Nature:** one of 25 (Jolly, Timid, Brave…), set when it's caught
- **Catch number:** e.g. *your 3rd Pikachu*, or *your very first Pikachu!*
- **Trainers:** who originally caught it, and the trade that brought it to you
- **Met at:** your trainer level when it was caught
- **Home region:** Kanto, Johto, Hoenn…

On a Pokémon's page, press `n` to give it a **nickname** (it keeps it if traded), or `f` to mark it as a **♥ favourite**. Favourites can't be traded or released.

### Duplicates and candy

Ended up with 20 Rattata? **Release** the extras for trainer XP and **candy**, then spend the candy to level up any Pokémon you like, such as a favourite.

| | How | You get |
|---|---|---|
| **Release one** | On its page, press `r` | +5 XP and 1 candy (a shiny: +50 XP and 10 candy) |
| **Release all duplicates** | Battle menu (`b`), then **Your bag**, then `r` | The same for each one |
| **Feed candy** | On a Pokémon's page, press `c` | It goes up one level (and may learn a new move) |

- **What can't be released:** ♥ favourites, and your last one of a kind, since it isn't a duplicate.
- **What a bulk release keeps:** your highest-level Pokémon of each kind, all favourites and all shinies.
- **Candy cost:** a level costs more candy the higher it is: 1 candy below Level 5, 2 at Levels 5-9, 3 at 10-14, and so on (Level 1 to 50 takes 274 candy).
- **Candy limit:** candy can only raise a Pokémon as high as your badges allow, the same levels as catching and obedience: Level 10 with no badges, 30 with 2, 50 with 4, 70 with 6, and any level with all 8. Past that, a Pokémon levels up by battling. Its Pokédex page shows the limit.
- **Shown on its page:** each Pokémon's level and what its next level costs.

Pokémon caught before poketerm 1.0 are all still there, marked *Caught before poketerm 1.0*, because their dates and natures weren't recorded back then.

## Catch history

Press `h` in the Pokédex to see your catching habits:

- **First and latest catch**, with the date and time
- **Rarest catch:** shinies first, then Mythical, Legendary and pseudo-legendary Pokémon, then any you've only caught once
- **Busiest day:** the day you caught the most
- **When you catch:** your catches split into morning, afternoon, evening and night, and what that makes you, e.g. *You're a night-time catcher!*

Every Pokémon you've caught counts, including ones you've since traded away. Pokémon received in trades don't count, because another trainer caught them.

## Daily challenges

Open your trainer profile (`p` in the Pokédex) and go to the **Daily** tab to see today's three challenges, such as:

- *Catch 3 Water-type Pokémon*, or *Catch a Dragon-type Pokémon*
- *Catch something from Johto*
- *Catch 5 Pokémon*
- *Catch a Pokémon you've never caught before*
- *Win a battle*

Each gives bonus trainer XP (50-100), and finishing all three gives 100 XP more. Everyone gets the same challenges on the same day, and new ones arrive at midnight. Rewards arrive by themselves after a catch, or when you open the Daily tab (e.g. for a battle you've won).

**Changing your computer's clock doesn't get you more challenges.** Before awarding anything, poketerm checks the real time online (with the same server its update check uses), so a clock set ahead is noticed and catches stamped in the "future" don't count. Turning the clock back after a jump forward pauses challenges until real time catches up, and each day's rewards can only be claimed once. When you're offline, rewards still work for up to 2 days after the last check.

## Settings

Open the Pokédex and press `s`. Use `↑` `↓` to move and `Enter` to change a setting. Changes are saved immediately and apply from the next terminal you open.

| Setting | Description |
|---|---|
| **Generations** | Which generations new terminals catch from. At least one must stay on; `a` turns them all back on |
| **System details** | Show or hide system information (OS, host, …) beside each catch |
| **Animations** | Play the Poké Ball animation when a trade completes, and the healing animation after a battle, or skip them |
| **Shiny sparkle in new terminals** | When you open a new terminal and it catches a shiny, stars burst around it, like in the games. It takes about half a second; turn it off and the shiny just appears |
| **Colour-blind friendly colours** | Blue and orange instead of green and red wherever colour means good or bad: the ✓ and ✗, HP and stat bars, and progress |
| **Daily update check** | Check once a day for a new version of poketerm |

**No colour at all?** Set the `NO_COLOR` environment variable (see [no-color.org](https://no-color.org)). The Pokédex then uses its plain text layout, with bold and highlighted rows so you can still see what's selected, and bars show their empty part as ░. The sprite shown when a terminal opens keeps its colours.

The bottom of the settings page shows your poketerm version. Settings are stored in `~/.local/share/poketerm/settings.conf` and kept when you update.

## Moving to a new computer

Take everything with you in one file: your Pokédex, trainer profile, achievements, every Pokémon's story, your settings and your trading identity, plus your battle record and gym badges, Elite Four progress, Hall of Fame, bag (items and candy) and daily challenges.

```bash
# On your old computer
poketerm --export                     # saves poketerm-<name>-<date>.poketerm

# On your new computer, after installing poketerm
poketerm --import poketerm-ash-2026-11-25.poketerm
```

- **Encrypted:** the file is protected by a passphrase you choose (at least 8 characters). It holds your trading identity, so keep it private.
- **Checked first:** a wrong passphrase, or a damaged or edited file, is refused before anything changes.
- **Asks before replacing:** the import shows what's in the file and what's on the new computer. It backs up the new computer's progress first.
- **Same identity:** other trainers still recognise you. After moving, trade from the new computer only.

## Achievements

There are 62 achievements to unlock. Some are hidden: you'll find them as you collect.

<details>
<summary>See the achievement list</summary>

**Pokédex milestones**
- First Pokémon caught
- 50, 100 and 905 Pokémon caught
- Complete each of Generations 1-8
- 2 hidden

**Catching**
- 3, 7, 30, 100 and 365 day catch streaks
- Catch 5 and 100 shiny Pokémon
- Catch 5 and 10 Pokémon in a day
- Catch the same Pokémon 10 and 25 times
- 2 hidden

**Trading**
- Complete your first, 5th, 25th and 100th trade
- Trade with 3 different trainers
- Use all 5 trades in one day
- 4 hidden

**Battles**
- Win your first, 10th and 50th battle against a trainer
- Win 10 practice battles
- Win a 6 against 6 battle
- Raise a Pokémon to level 50
- 4 hidden

**Levels**
- Reach level 10 and 25
- Reach 1,000, 10,000 and 50,000 total XP
- 2 hidden

**Special collections**
- 8 hidden

</details>

## Updating

```bash
poketerm --update
```

Your progress and settings are kept, and backed up to `~/.local/share/poketerm/backups` first. If an update fails part-way, the previous version is restored automatically. poketerm also checks once a day and tells you when a new version is available. You can turn this off in [Settings](#settings) or with `POKETERM_NO_UPDATE_CHECK=1`.

```bash
poketerm --update --check     # check whether an update is available
poketerm --update 0.0.7       # install a specific version (add --force to go back)
poketerm --update --beta      # get pre-release versions early
```

> **Upgrading from 0.0.6 or earlier?** Those versions can't update themselves. Update once with `cd poketerm && git pull && ./install.sh --update`. After that, `poketerm --update` works.

## Uninstalling

```bash
cd poketerm
./install.sh --uninstall
```

This removes poketerm and its data. Afterwards, delete the block between `# >>> POKETERM SCRIPT BEGIN >>>` and `# <<< POKETERM SCRIPT END <<<` from your `~/.zshrc`.

## Troubleshooting

<details>
<summary><b>Powerlevel10k shows "Console output during zsh initialization detected"</b></summary>

poketerm prints when a terminal opens, so its block in `~/.zshrc` must come before Powerlevel10k's instant prompt. The installer places it there, so updating fixes it. To fix it by hand, move the `POKETERM SCRIPT` block above the line `# Enable Powerlevel10k instant prompt`.

</details>

<details>
<summary><b>Trading can't find other trainers</b></summary>

- Check that you're both on the same network and both have the trade page open.
- On macOS, allow your terminal app under **System Settings → Privacy & Security → Local Network**.
- Some networks (such as guest or office Wi-Fi) block devices from seeing each other. Press `c` and type the address shown on your friend's trade page instead.

</details>

## Development

```bash
files/tests/test.sh               # end-to-end tests in a throwaway HOME (-v for details)
poketerm --update --from .        # install this checkout as a normal build
./release.sh 1.0.0-beta.1         # publish a pre-release (only --beta users get it)
./release.sh 1.0.0                # publish a stable release from main
./release.sh 1.0.0 --dry-run      # run every check without publishing
```

`release.sh` checks:
- the version is newer than the last release;
- there are no uncommitted changes;
- the full test suite passes.

It then updates `VERSION`, tags the release, pushes it, and creates the GitHub release. That needs the [GitHub CLI](https://cli.github.com/).

Contributions are welcome: fork the repo and open a pull request.

### Roadmap

- Generation 9 (waiting on support in pokemon-colorscripts)

## Credits

- Pokémon and all related names, designs and branding are trademarks of [The Pokémon Company](https://www.pokemon.com/uk). poketerm is a fan project and isn't affiliated with or endorsed by them.
- [pokemon-colorscripts](https://gitlab.com/phoneybadger/pokemon-colorscripts) for the sprites.
- [pokemon-go-colorscripts](https://github.com/scottmckendry/pokemon-go-colorscripts) (MIT), a faster Go build of the same sprites. The installer pins a reviewed release and checks its SHA256.
- [PokéAPI](https://pokeapi.co/) for Pokémon data, including every Pokémon's moves, growth rate, experience, evolutions and which are legendary or mythical (bundled with poketerm, so it all works offline; `tools/build_battle_data.py` rebuilds it).

## Support poketerm

poketerm is free, and I build it in my spare time. If it brightens up your terminal and you'd like to say thanks, you can buy me a coffee on Ko-fi. It's entirely optional, and it helps keep new features coming.

[![Buy me a coffee on Ko-fi](https://ko-fi.com/img/githubbutton_sm.svg)](https://ko-fi.com/chriswood96426)

## License

[MIT](LICENSE) © 2025 Christopher Wood
