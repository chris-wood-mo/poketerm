"""Items found after winning battles, besides the battle items (battle.ITEMS):
evolution stones and other evolution items, and items a Pokemon can hold.
All of them are rare, and the evolution stones very rare (see CHANCE).

    kind "stone"  - used on a Pokemon from the bag to make it evolve
                    (Fire Stone, Thunder Stone... and Tart Apple, Cracked Pot...)
    kind "held"   - given to a Pokemon to hold (bag, or its Pokedex page). Some
                    work in battle (Leftovers, berries); some make it evolve when
                    it's traded or levels up while holding them (Metal Coat...);
                    the Everstone stops it evolving.
"""

# id: (name, kind, what it does, chance per item drawn after a win, in %)
FINDS = {
    # Evolution stones: very rare (any stone: about 1 in 200 items found)
    "fire-stone": ("Fire Stone", "stone", "Makes certain Pokemon evolve", 0.05),
    "water-stone": ("Water Stone", "stone", "Makes certain Pokemon evolve", 0.05),
    "thunder-stone": ("Thunder Stone", "stone", "Makes certain Pokemon evolve", 0.05),
    "leaf-stone": ("Leaf Stone", "stone", "Makes certain Pokemon evolve", 0.05),
    "moon-stone": ("Moon Stone", "stone", "Makes certain Pokemon evolve", 0.05),
    "sun-stone": ("Sun Stone", "stone", "Makes certain Pokemon evolve", 0.05),
    "shiny-stone": ("Shiny Stone", "stone", "Makes certain Pokemon evolve", 0.05),
    "dusk-stone": ("Dusk Stone", "stone", "Makes certain Pokemon evolve", 0.05),
    "dawn-stone": ("Dawn Stone", "stone", "Makes certain Pokemon evolve", 0.05),
    "ice-stone": ("Ice Stone", "stone", "Makes certain Pokemon evolve", 0.05),
    "tart-apple": ("Tart Apple", "stone", "Makes Applin evolve into Flapple", 0.03),
    "sweet-apple": ("Sweet Apple", "stone", "Makes Applin evolve into Appletun", 0.03),
    "cracked-pot": ("Cracked Pot", "stone", "Makes Sinistea evolve", 0.03),
    "scroll-of-darkness": ("Scroll of Darkness", "stone", "Makes Kubfu evolve", 0.03),
    # Evolution items a Pokemon holds (to evolve when traded, or when it levels up)
    "metal-coat": ("Metal Coat", "held", "Boosts Steel moves; trade evolution item", 0.03),
    "kings-rock": ("King's Rock", "held", "May make the target flinch; trade evolution item", 0.03),
    "dragon-scale": ("Dragon Scale", "held", "Trade evolution item (Seadra)", 0.03),
    "up-grade": ("Up-Grade", "held", "Trade evolution item (Porygon)", 0.03),
    "dubious-disc": ("Dubious Disc", "held", "Trade evolution item (Porygon2)", 0.03),
    "protector": ("Protector", "held", "Trade evolution item (Rhydon)", 0.03),
    "electirizer": ("Electirizer", "held", "Trade evolution item (Electabuzz)", 0.03),
    "magmarizer": ("Magmarizer", "held", "Trade evolution item (Magmar)", 0.03),
    "reaper-cloth": ("Reaper Cloth", "held", "Trade evolution item (Dusclops)", 0.03),
    "prism-scale": ("Prism Scale", "held", "Trade evolution item (Feebas)", 0.03),
    "deep-sea-tooth": ("Deep Sea Tooth", "held", "Trade evolution item; doubles Clamperl's Sp. Atk", 0.03),
    "deep-sea-scale": ("Deep Sea Scale", "held", "Trade evolution item; doubles Clamperl's Sp. Def", 0.03),
    "sachet": ("Sachet", "held", "Trade evolution item (Spritzee)", 0.03),
    "whipped-dream": ("Whipped Dream", "held", "Trade evolution item (Swirlix)", 0.03),
    "razor-claw": ("Razor Claw", "held", "Raises critical-hit ratio; evolves Sneasel at night", 0.03),
    "razor-fang": ("Razor Fang", "held", "May make the target flinch; evolves Gligar at night", 0.03),
    "oval-stone": ("Oval Stone", "held", "Evolves Happiny in the daytime", 0.03),
    # Held items for battle
    "everstone": ("Everstone", "held", "Stops the holder from evolving", 0.1),
    "leftovers": ("Leftovers", "held", "Restores 1/16 of max HP every turn", 0.1),
    "lum-berry": ("Lum Berry", "held", "Cures any status condition once", 0.5),
    "sitrus-berry": ("Sitrus Berry", "held", "Restores 1/4 of max HP at half HP, once", 0.8),
    "oran-berry": ("Oran Berry", "held", "Restores 10 HP at half HP, once", 1.5),
}


def name(item):
    return FINDS.get(item, (item.replace("-", " ").title(),))[0]


def kind(item):
    return FINDS.get(item, ("", ""))[1]


def is_berry(item):
    return bool(item) and item.endswith("-berry")
