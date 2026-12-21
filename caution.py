"""Which missions the turned-on mods change, so their diamonds can carry a warning.

A pak "touches" a mission if it holds that mission's level file, a file of a tile group or art pack the mission uses,
decor of a DLC the mission places, or an enemy of the mission's own DLC. Only each pak's list of files is read, so a
file that is only added is counted like one that is changed. Nothing is blocked: it is a warning.
"""
import shutil
from pathlib import Path

import paks

# number, level name, title, tile groups, art packs, DLC decor folders it places (worked out from the game's level files)
TABLE = [
    (1, "squidcoast", "Squid Coast", "lobby runeroom squidcoast", "squidcoast", ""),
    (2, "creeperwoods", "Creeper Woods", "cacticanyon_es_u creeperwoods creeperwoods_es creeperwoods_es_cave crypts deserttemple_es_s deserttemple_es_t genericwoods highblockhalls_es_h highblockhalls_es_w houses openwoods pumpkinpastures_es_c pumpkinpastures_es_i runeroom soggyswamp_es_t", "creeperwoods", "dlc4"),
    (3, "pumpkinpastures", "Pumpkin Pastures", "cacticanyon_es_u creeperwoods_es_cave crypts deserttemple_es_s deserttemple_es_t highblockhalls_es_h highblockhalls_es_w houses openwoods ppextended pumpkinpastures pumpkinpastures_es pumpkinpastures_es_c pumpkinpastures_es_i runeroom soggyswamp_es_t", "pumpkinpastures", "dlc4"),
    (4, "soggyswamp", "Soggy Swamp", "cacticanyon_es_u creeperwoods_es_cave deserttemple_es_s deserttemple_es_t highblockhalls_es_h highblockhalls_es_w pumpkinpastures_es_c pumpkinpastures_es_i runeroom soggycave soggyswamp soggyswamp_es soggyswamp_es_t", "soggyswamp", ""),
    (5, "mooncorecaverns", "Redstone Mines", "genericcaves redstonemines runeroom", "mooncorecaverns", ""),
    (6, "fieryforge", "Fiery Forge", "fieryforge runeroom", "redstonemines", ""),
    (7, "deserttemple", "Desert Temple", "cacticanyon_es_u creeperwoods_es_cave deserttemple deserttemple_es deserttemple_es_s deserttemple_es_t highblockhalls_es_h highblockhalls_es_w lowertemple pumpkinpastures_es_c pumpkinpastures_es_i runeroom soggyswamp_es_t", "deserttemple", ""),
    (9, "highblockhalls", "Highblock Halls", "cacticanyon_es_u creeperwoods_es_cave deserttemple_es_s deserttemple_es_t highblockhalls highblockhalls_es highblockhalls_es_h highblockhalls_es_w prisondungeon pumpkinpastures_es_c pumpkinpastures_es_i runeroom soggyswamp_es_t", "highblockhalls", ""),
    (10, "obsidianpinnacle", "Obsidian Pinnacle", "obsidianpinnacle prisondungeon", "highblockhalls obsidianpinnacle", ""),
    (11, "cacticanyon", "Cacti Canyon", "cacticanyon cacticanyon_es cacticanyon_es_u creeperwoods_es_cave deserttemple_es_s deserttemple_es_t highblockhalls_es_h highblockhalls_es_w pumpkinpastures_es_c pumpkinpastures_es_i runeroom soggyswamp_es_t", "cacticanyon", ""),
    (42, "creepycrypt", "Creepy Crypt", "cacticanyon_es_u creeperwoods creeperwoods_es creeperwoods_es_cave crypts deserttemple_es_s deserttemple_es_t genericwoods highblockhalls_es_h highblockhalls_es_w houses openwoods pumpkinpastures_es_c pumpkinpastures_es_i runeroom soggyswamp_es_t", "creeperwoods", "dlc4"),
    (43, "soggycave", "Soggy Cave", "runeroom soggycave soggyswamp", "soggyswamp", ""),
    (44, "underhalls", "Underhalls", "cacticanyon_es_u creeperwoods_es_cave deserttemple_es_s deserttemple_es_t highblockhalls highblockhalls_es highblockhalls_es_h highblockhalls_es_w prisondungeon pumpkinpastures_es_c pumpkinpastures_es_i runeroom soggyswamp_es_t", "highblockhalls", ""),
    (45, "archhaven", "Arch Haven", "archhaven", "jungle", ""),
    (46, "lowertemple", "Lower Temple", "deserttemple lowertemple runeroom", "deserttemple", ""),
    (47, "mooshroomisland", "Mooshroom Island", "mycelia", "mycelia", ""),
    (48, "woodlandmansion", "Woodland Mansion", "woodlandmansion woodlandmansionprison", "creeperwoods", "dlc4"),
    (49, "spidercave", "Spider Cave", "spidercave", "creeperwoods", "dlc4"),
    (50, "dingyjungle", "Dingy Jungle", "dingyjungle sub_fossil sub_junglehut sub_lava sub_river_under sub_treasurecave sub_tree", "dingyjungle", ""),
    (51, "overgrowntemple", "Overgrown Temple", "overgrowntemple sub_boobytrap sub_spidernest sub_steamchamber sub_templetunnel sub_treasureroom sub_troom", "overgrowntemple", ""),
    (52, "bamboobluff", "Panda Plateau", "bamboobluff bamboobluff_cave sub_bamboo_cab sub_creeperpit sub_dankcave sub_panda_temp sub_pandanest sub_rockpool", "bamboobluff", ""),
    (53, "frozenfjord", "Frosted Fjord", "frozenfjord frozenfjord_cave sub_frozen_ship sub_frozencave sub_igloo sub_iron_mine sub_outpost sub_riverlock", "frozenfjord", ""),
    (54, "lonelyfortress", "Lone Fortress", "lonelyfortress sub_bailey sub_battlements sub_dininghall sub_icedungeon sub_royalquarters sub_staff", "lonelyfortress", ""),
    (55, "lostsettlement", "Lost Settlement", "lostsettlement sub_gloomycave sub_icecabin sub_lightcave sub_lookout sub_shelter sub_shrine", "lostsettlement", ""),
    (92, "crimsonforest", "Crimson Forest", "crimsonforest", "nether", "dlc4"),
    (93, "basaltdeltas", "Basalt Deltas", "basaltdeltas", "basaltdeltas", "dlc4"),
    (94, "warpedforest", "Warped Forest", "hm_warpedforest warpedforest", "warpedforest", "dlc4"),
    (95, "soulsandvalley", "Soul Sand Valley", "soulsandvalley", "nether", "dlc4"),
    (96, "netherwastes", "Nether Wastes", "netherfortress netherwastes", "nether", "dlc4"),
    (97, "netherfortress", "Nether Fortress", "netherfortress", "nether", "dlc4"),
    (117, "windsweptpeaks", "Windswept Peaks", "sub_misty_vista sub_mountain_cabin sub_mountaincave sub_ravine_ruins windsweptpeaks", "windsweptpeaks", "dlc3"),
    (118, "galesanctum", "Gale Sanctum", "galesanctum galesanctum2 gs_level_links gs_level_links_02 gs_level_links_03 sub_gauntlet_gales sub_golem_workshop sub_llama_lockin sub_skyroom", "galesanctum", "dlc3"),
    (119, "endlessrampart", "Colossal Rampart", "endlessrampart sub_rampart_garrison sub_rampart_workshop sub_ramparts_outpost sub_stables_2", "endlessrampart", "dlc3"),
    (120, "gauntletgales", "Gauntlet of Gales", "gauntletgales", "galesanctum", "dlc3"),
    (133, "coralrise", "Coral Rise", "coralrise coralrise_02 coralrise_end sub_bilge sub_hydrothermalvent sub_sandstoneruins sub_twilightcavern", "coralrise", "dlc5"),
    (134, "abyssalmonument", "Abyssal Monument", "abyssalmonument abyssalmonument_03 abyssalmonumentintro sub_dry_dry_dungeon sub_pufferfish_panic sub_pyramid_point", "abyssalmonument", "dlc5"),
    (135, "radiantravine", "Radiant Ravine", "radiantravine radiantravine_02 radiantravine_cave sub_lavamonument sub_the_crater sub_tropical_slime", "radiantravine", "dlc5"),
    (145, "enderwilds", "End Wilds", "enderwilds enderwilds_02 sub_endcity sub_endship sub_endtower sub_obsidiancavern", "enderwilds", "dlc6"),
    (146, "blightedcitadel", "Broken Citadel", "blightedcitadel blightedcitadel_02 sub_astrayarchipel sub_endshrine sub_gatetower sub_mountainsidecave", "blightedcitadel", "dlc6"),
    (147, "thestronghold", "The Stronghold", "sub_strongholdvault the_stronghold_02 thestronghold", "thestronghold", "dlc3 dlc6"),
]
# the missions that belong to each DLC folder: a changed enemy of that DLC is theirs
DLC_MISSIONS = {"dlc3": (117, 118, 119, 120), "dlc4": (92, 93, 94, 95, 96, 97), "dlc5": (133, 134, 135),
                "dlc6": (145, 146, 147)}
MOD = "MissionCaution"                      # the Lua mod that draws the warnings
SCRIPT = Path(__file__).resolve().parent / "lua" / "caution.lua"
DATA = "dungeons/content/data/"


def _index():
    levels, groups, packs, decor = {}, {}, {}, {}
    for number, name, _, group_names, pack_names, dlcs in TABLE:
        levels[name] = number
        for table, names in ((groups, group_names), (packs, pack_names), (decor, dlcs)):
            for key in names.split():
                table.setdefault(key, set()).add(number)
    return levels, groups, packs, decor


LEVELS, GROUPS, PACKS, DECOR = _index()
TITLES = {number: title for number, _, title, *_ in TABLE}


def missions_of(path):
    """The mission numbers a file in a pak touches."""
    parts = path.lower().split("/")
    if parts[:3] == ["dungeons", "content", "data"] and len(parts) > 5 - 1:
        if parts[3:5] == ["lovika", "levels"] and len(parts) == 6:
            number = LEVELS.get(parts[5].removesuffix(".json"))
            return {number} if number else set()
        if parts[3:5] == ["lovika", "objectgroups"] and len(parts) > 6:
            return GROUPS.get(parts[5], set())
        if parts[3] == "resourcepacks" and len(parts) > 5:
            return PACKS.get(parts[4], set())
    if parts[:2] == ["dungeons", "content"] and len(parts) > 4 and parts[2].startswith("content_dlc"):
        dlc = parts[2].removeprefix("content_")
        if parts[3] == "decor":
            return DECOR.get(dlc, set())
        if parts[3:6] == ["actors", "characters", "enemies"]:
            return set(DLC_MISSIONS.get(dlc, ()))
    return set()


def scan(folder, names):
    """{mission number: [names of the turned-on paks that touch it]} for the paks `names`."""
    found = {}
    for name in names:
        touched = set()
        for path in paks.file_names(Path(folder) / (name + ".pak")) or []:
            touched |= missions_of(path)
        for number in touched:
            found.setdefault(number, []).append(name)
    return found


def who(names):
    """The mods' names as the diamond shows them: two, then how many more."""
    shown = [" ".join(n.replace("|", " ").split()) for n in names[:2]]
    return ", ".join(shown) + (f" and {len(names) - 2} more" if len(names) > 2 else "")


def install(lua_mods, found, on):
    """Put the warning mod and its list in UE4SS's Mods folder, or switch it off. True if anything changed."""
    folder = Path(lua_mods) / MOD
    marker = folder / "enabled.txt"
    if not (on and found):
        if marker.exists():
            marker.unlink()
            return True
        return False
    (folder / "Scripts").mkdir(parents=True, exist_ok=True)
    wanted = {folder / "Scripts" / "main.lua": SCRIPT.read_bytes(),
              folder / "warnings.txt": "".join(f"{number}|{who(names)}\n" for number, names in sorted(found.items())
                                               ).encode("utf-8"),
              marker: b""}
    changed = False
    for path, content in wanted.items():
        if not path.is_file() or path.read_bytes() != content:
            path.write_bytes(content)
            changed = True
    return changed
