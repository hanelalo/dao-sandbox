"""构建 V2.0 M25 内置大世界剧本《焚天炎域录》（backend/fixtures/grand_martial）。"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.config import APP_VERSION, SCHEMA_VERSION  # noqa: E402
from app.core.state_manager import StateManager  # noqa: E402
from app.schemas.agenda import Agenda  # noqa: E402
from app.schemas.character import (  # noqa: E402
    Bottleneck,
    Character,
    CharacterStatus,
    CharacterTier,
    CognitiveCard,
    EvolvingProfile,
    ImmutableCore,
    Progression,
    Relationship,
)
from app.schemas.entities import (  # noqa: E402
    Faction,
    FactionMember,
    FactionRelation,
    FactionStrength,
    Item,
    ItemKind,
    Location,
    LocationKind,
    PowerSystem,
    Realm,
    RealmStage,
)
from app.schemas.events import EventChunk, MemoryRef, WorldEvent  # noqa: E402
from app.schemas.knowledge import Acquaintance, Fact, Persona  # noqa: E402
from app.schemas.lore import Lorebook, LoreEntry  # noqa: E402
from app.schemas.narrative import (  # noqa: E402
    Arc,
    Commitment,
    Thread,
    Volume,
    VolumeLibrary,
)
from app.schemas.preset import ScenePreset, ScenePresetLibrary  # noqa: E402
from app.schemas.timeline import Timeline  # noqa: E402
from app.schemas.world import (  # noqa: E402
    MacroState,
    RumorItem,
    World,
    WorldClock,
    WorldMeta,
)


def _dump_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    path.write_text(text, encoding="utf-8")


def _build_power_system() -> PowerSystem:
    stage_names = [
        "一阶",
        "二阶",
        "三阶",
        "四阶",
        "五阶",
        "六阶",
        "七阶",
        "八阶",
        "九阶",
    ]
    realm_names = [
        ("realm_01", "淬体境", "气血充盈百脉通畅方可引炎入体。"),
        ("realm_02", "聚炎境", "凝聚炎漩于气海，能借器物施展玄技。"),
        ("realm_03", "炎师境", "炎气外放凝纱护体，可在城池担纲教习。"),
        ("realm_04", "大炎师", "炎气化铠离体三丈，一方势力中坚支柱。"),
        ("realm_05", "灵宗境", "可踏空短行并借天地炎息，号为一宗之长。"),
        ("realm_06", "灵王境", "炎翼生姿统御百里，已具王级话语权。"),
        ("realm_07", "灵皇境", "引动天地元炎洗礼，足以开宗立朝。"),
        ("realm_08", "灵尊境", "举手投足封锁虚空，超然域外名宿。"),
        ("realm_09", "半圣境", "触摸圣道法则边缘，寿元千载难逢敌手。"),
        ("realm_10", "炎帝境", "万火俯首号令炎域，千年仅闻一尊的绝巅。"),
    ]
    realms = [
        Realm(
            id=rid,
            name=rname,
            order=idx + 1,
            stages=[RealmStage(name=s) for s in stage_names],
            breakthrough_rule=rule,
        )
        for idx, (rid, rname, rule) in enumerate(realm_names)
    ]
    return PowerSystem(
        name="焚天炎阶十重",
        realms=realms,
        cross_realm_rule=(
            "同境三阶内可凭玄阶以上秘技与异火微芒周旋；跨越一整个大境界需付出"
            "重伤或燃命代价，绝不允许无因果跨两阶碾压。"
        ),
    )


def _build_locations() -> list[Location]:
    # 42 个层次分明的地域（1 大陆 + 4 大域 + 7 城/邦 + 30 险地/建筑）
    specs: list[tuple[str, str, LocationKind, str | None, str | None, int, str]] = [
        (
            "loc_cont_01",
            "焚天大陆",
            "continent",
            None,
            None,
            1,
            "炎气纵横的无垠大陆，宗门皇朝与荒古禁地并存。",
        ),
        (
            "loc_reg_east",
            "东荒炎域",
            "region",
            "loc_cont_01",
            "fac_02",
            2,
            "玄剑宗与加玛诸城所在，灵气中庸却暗藏异火古迹。",
        ),
        (
            "loc_reg_south",
            "南离炽原",
            "region",
            "loc_cont_01",
            "fac_04",
            3,
            "地火喷涌的火山丘陵，天焚阁与黑石坊市交错其间。",
        ),
        (
            "loc_reg_north",
            "极北玄霜",
            "region",
            "loc_cont_01",
            "fac_08",
            4,
            "万年冰封的北荒雪原，寒霜宫镇守极寒灵脉。",
        ),
        (
            "loc_reg_central",
            "中州王城",
            "region",
            "loc_cont_01",
            "fac_12",
            2,
            "百家宗门朝圣之枢，星辰学院与炎域王庭屹立于此。",
        ),
    ]

    cities: list[tuple[str, str, str, str | None, int, str]] = [
        ("loc_city_yan", "乌坦炎城", "loc_reg_east", "fac_01", 1, "萧氏根基所在边城。"),
        ("loc_city_jian", "云岚剑都", "loc_reg_east", "fac_02", 2, "玄剑宗外山重镇。"),
        (
            "loc_city_yao",
            "百草药都",
            "loc_reg_east",
            "fac_03",
            1,
            "丹香千里的炼药重城。",
        ),
        (
            "loc_city_hei",
            "黑角乱市",
            "loc_reg_south",
            "fac_05",
            4,
            "法外之地的灰色交易城。",
        ),
        (
            "loc_city_sha",
            "赤沙哨城",
            "loc_reg_south",
            "fac_06",
            3,
            "大漠商道咽喉与佣兵集散地。",
        ),
        (
            "loc_city_shuang",
            "玄冰壁城",
            "loc_reg_north",
            "fac_08",
            3,
            "抗御极寒兽潮的坚城。",
        ),
        (
            "loc_city_di",
            "炎京帝城",
            "loc_reg_central",
            "fac_12",
            2,
            "炎域最高学府与王庭都会。",
        ),
    ]
    for cid, name, parent, fac, danger, desc in cities:
        specs.append((cid, name, "city", parent, fac, danger, desc))

    sites: list[tuple[str, str, LocationKind, str, str | None, int, str]] = [
        (
            "loc_site_01",
            "萧氏演武场",
            "building",
            "loc_city_yan",
            "fac_01",
            1,
            "宗族少年测验斗气的青石校场。",
        ),
        (
            "loc_site_02",
            "炎城后山林",
            "site",
            "loc_city_yan",
            "fac_01",
            2,
            "少年主角秘密修习禁诀的山涧密林。",
        ),
        (
            "loc_site_03",
            "乌坦拍卖场",
            "building",
            "loc_city_yan",
            "fac_09",
            1,
            "聚宝商盟在边城的金字招牌行。",
        ),
        (
            "loc_site_04",
            "米特尔分楼",
            "building",
            "loc_city_yan",
            "fac_09",
            1,
            "珍稀功法与药材拍卖柜台。",
        ),
        (
            "loc_site_05",
            "玄剑山门",
            "site",
            "loc_city_jian",
            "fac_02",
            2,
            "云雾缭绕的三千级登天石阶。",
        ),
        (
            "loc_site_06",
            "青云演武殿",
            "building",
            "loc_city_jian",
            "fac_02",
            2,
            "玄剑宗举行三年论剑的主殿。",
        ),
        (
            "loc_site_07",
            "剑冢外谷",
            "site",
            "loc_city_jian",
            "fac_02",
            3,
            "残剑插满山壁的历练剑谷。",
        ),
        (
            "loc_site_08",
            "万药鼎阁",
            "building",
            "loc_city_yao",
            "fac_03",
            1,
            "炼药大比专用百鼎金阶。",
        ),
        (
            "loc_site_09",
            "百草灵圃",
            "site",
            "loc_city_yao",
            "fac_03",
            2,
            "培育百年冰灵焰草的药谷。",
        ),
        (
            "loc_site_10",
            "天工锻炉",
            "building",
            "loc_city_yao",
            "fac_07",
            2,
            "天工坊铸造玄器重甲的巨炉。",
        ),
        (
            "loc_site_11",
            "魔兽山脉外围",
            "site",
            "loc_reg_east",
            None,
            3,
            "低阶魔核与草药富集的密林地带。",
        ),
        (
            "loc_site_12",
            "青山裂谷",
            "site",
            "loc_reg_east",
            "fac_06",
            4,
            "佣兵护送与偷袭频发的深渊峡谷。",
        ),
        (
            "loc_site_13",
            "紫晶矿洞",
            "site",
            "loc_reg_east",
            None,
            4,
            "四阶魔兽伴生紫晶源脉的洞窟。",
        ),
        (
            "loc_site_14",
            "塔戈尔流沙",
            "site",
            "loc_reg_south",
            None,
            4,
            "终年炽热且暗藏蛇人秘殿的荒漠。",
        ),
        (
            "loc_site_15",
            "炎神古殿遗址",
            "realm_space",
            "loc_reg_south",
            None,
            5,
            "传说镇压青莲地心火的地下岩浆海。",
        ),
        (
            "loc_site_16",
            "地底岩浆河",
            "site",
            "loc_city_hei",
            None,
            5,
            "双头火灵蛇盘踞的炽热火脉。",
        ),
        (
            "loc_site_17",
            "天焚练气塔",
            "building",
            "loc_city_di",
            "fac_11",
            3,
            "依靠地底陨落心炎驱动的修炼高塔。",
        ),
        (
            "loc_site_18",
            "暗影地牢",
            "building",
            "loc_city_hei",
            "fac_05",
            4,
            "暗影殿关押强敌与抽取残魂的秘所。",
        ),
        (
            "loc_site_19",
            "黑角暗拍殿",
            "building",
            "loc_city_hei",
            "fac_05",
            3,
            "黑夜开市的高危黑市大殿。",
        ),
        (
            "loc_site_20",
            "玄冥鬼窟",
            "site",
            "loc_city_hei",
            "fac_10",
            5,
            "玄冥教祭炼魂幡的幽暗石窟。",
        ),
        (
            "loc_site_21",
            "赤沙驿馆",
            "building",
            "loc_city_sha",
            "fac_06",
            2,
            "大漠行商休整饮酒的土垒客栈。",
        ),
        (
            "loc_site_22",
            "青莲火井",
            "site",
            "loc_city_sha",
            None,
            5,
            "青色莲座灵火余波喷涌的废井。",
        ),
        (
            "loc_site_23",
            "天焚总舵",
            "building",
            "loc_reg_south",
            "fac_04",
            3,
            "天焚阁操控南离火道商路的高楼。",
        ),
        (
            "loc_site_24",
            "熔火铸兵殿",
            "building",
            "loc_reg_south",
            "fac_07",
            3,
            "借助火山地脉炼制皇级战傀的工坊。",
        ),
        (
            "loc_site_25",
            "极寒冰渊",
            "site",
            "loc_city_shuang",
            "fac_08",
            5,
            "寒风如刀的绝境冰裂谷。",
        ),
        (
            "loc_site_26",
            "寒霜圣池",
            "building",
            "loc_city_shuang",
            "fac_08",
            3,
            "寒霜宫圣女闭关淬炼冰心的灵池。",
        ),
        (
            "loc_site_27",
            "古墓雪窟",
            "site",
            "loc_reg_north",
            None,
            5,
            "远古圣者遗留残魂与骨灵火的雪窟。",
        ),
        (
            "loc_site_28",
            "星辰藏书阁",
            "building",
            "loc_city_di",
            "fac_11",
            2,
            "收录炎域三千年功法卷宗的九层楼。",
        ),
        (
            "loc_site_29",
            "炎京金銮台",
            "building",
            "loc_city_di",
            "fac_12",
            2,
            "炎域王庭召见十大宗门使节的高台。",
        ),
        (
            "loc_site_30",
            "天枢观星坛",
            "site",
            "loc_city_di",
            "fac_12",
            3,
            "推演天外秘境开启周期的古老石坛。",
        ),
    ]
    specs.extend(sites)

    adj_pairs = [
        ("loc_city_yan", "loc_city_jian", 4),
        ("loc_city_yan", "loc_city_yao", 3),
        ("loc_city_jian", "loc_city_yao", 2),
        ("loc_city_yao", "loc_city_sha", 6),
        ("loc_city_sha", "loc_city_hei", 5),
        ("loc_city_jian", "loc_city_di", 9),
        ("loc_city_di", "loc_city_shuang", 11),
        ("loc_city_hei", "loc_site_15", 2),
        ("loc_city_sha", "loc_site_22", 3),
        ("loc_city_shuang", "loc_site_27", 4),
    ]
    adj_map: dict[str, dict[str, int]] = {s[0]: {} for s in specs}
    for a, b, days in adj_pairs:
        adj_map[a][b] = days
        adj_map[b][a] = days

    return [
        Location(
            id=lid,
            name=name,
            kind=kind,
            parent_id=parent_id,
            controlled_by=ctrl,
            adjacent=adj_map[lid],
            danger_level=danger,
            description=desc,
            tags=[kind],
        )
        for lid, name, kind, parent_id, ctrl, danger, desc in specs
    ]


def _faction_specs() -> list[
    tuple[str, str, str, int, str, str, list[tuple[str, FactionRelation]], str]
]:
    return [
        (
            "fac_01",
            "萧氏宗族",
            "昔年风光今沦落边城的武道世家，仍存祖传古玉血脉。",
            "loc_city_yan",
            2,
            "realm_04",
            [("fac_02", "hostile"), ("fac_09", "friendly"), ("fac_03", "friendly")],
            "守住家族基业并查清古玉来历。",
        ),
        (
            "fac_02",
            "玄剑宗",
            "东荒第一剑道大宗，宗门弟子傲骨铮铮，近期力推三年之约。",
            "loc_city_jian",
            4,
            "realm_07",
            [("fac_01", "hostile"), ("fac_05", "hostile"), ("fac_12", "allied")],
            "以三年之约立威东荒并清剿暗影势力。",
        ),
        (
            "fac_03",
            "万药谷",
            "汇聚全炎域七成炼药师的圣地，丹药通商诸国。",
            "loc_city_yao",
            4,
            "realm_07",
            [("fac_01", "friendly"), ("fac_09", "allied"), ("fac_10", "hostile")],
            "筹办九洲炼药大会并寻觅异火火种。",
        ),
        (
            "fac_04",
            "天焚阁",
            "南离炽原火系宗门，擅控地火阵法与火属战技。",
            "loc_site_23",
            3,
            "realm_06",
            [("fac_06", "friendly"), ("fac_08", "rival"), ("fac_05", "hostile")],
            "勘探炎神古殿以图收服青莲地心火。",
        ),
        (
            "fac_05",
            "暗影殿",
            "隐伏黑角乱市的刺杀与魂道暗桩，专猎灵体与高阶残魂。",
            "loc_city_hei",
            4,
            "realm_08",
            [("fac_02", "hostile"), ("fac_11", "hostile"), ("fac_10", "allied")],
            "暗中搜寻各家古玉印记并抓捕炼药宗师残魂。",
        ),
        (
            "fac_06",
            "赤沙佣兵团",
            "活跃南离大漠与青山裂谷的豪侠团伙，重金求酬讲义气。",
            "loc_city_sha",
            2,
            "realm_05",
            [("fac_04", "friendly"), ("fac_09", "friendly"), ("fac_10", "hostile")],
            "开辟青山至赤沙的新商路并探寻古井宝藏。",
        ),
        (
            "fac_07",
            "天工坊",
            "以炼制魔核战傀与玄阶甲兵闻名的奇技宗门。",
            "loc_site_10",
            3,
            "realm_06",
            [("fac_03", "allied"), ("fac_09", "allied")],
            "锻造能抵御灵皇级威压的炎纹战傀。",
        ),
        (
            "fac_08",
            "寒霜宫",
            "极北雪原冰系古教，女修清冷孤高，护短极深。",
            "loc_city_shuang",
            4,
            "realm_08",
            [("fac_04", "rival"), ("fac_11", "friendly"), ("fac_10", "hostile")],
            "查明极北古墓异动并守护圣池寒脉。",
        ),
        (
            "fac_09",
            "聚宝商盟",
            "遍布四域的金字拍卖商会，与诸侯皇室皆有交易。",
            "loc_site_03",
            4,
            "realm_06",
            [("fac_01", "friendly"), ("fac_03", "allied"), ("fac_07", "allied")],
            "垄断异火线索拍卖权并拓展极北冰原商线。",
        ),
        (
            "fac_10",
            "玄冥教",
            "南离黑域邪宗，驱使怨魂傀儡掠夺丹药矿脉。",
            "loc_site_20",
            3,
            "realm_07",
            [("fac_05", "allied"), ("fac_03", "hostile"), ("fac_08", "hostile")],
            "伏击百草药队并抢夺紫晶源脉。",
        ),
        (
            "fac_11",
            "星辰学院",
            "立于中州之巅的无国界强校，内院天焚塔镇压陨落心炎。",
            "loc_city_di",
            5,
            "realm_09",
            [("fac_08", "friendly"), ("fac_05", "hostile"), ("fac_12", "friendly")],
            "选拔新一届强榜弟子并稳固天焚炼气塔火封。",
        ),
        (
            "fac_12",
            "炎域王庭",
            "名义统辖东荒至中州诸邦的皇族共主，讲究制衡。",
            "loc_city_di",
            5,
            "realm_09",
            [("fac_02", "allied"), ("fac_11", "friendly")],
            "借十宗大比平衡玄剑宗与星辰学院势力。",
        ),
    ]


def _build_characters_and_factions(
    power: PowerSystem,
) -> tuple[list[Character], list[Faction]]:
    tier_cycle: list[CharacterTier] = (
        ["protagonist"] * 2 + ["major"] * 12 + ["minor"] * 30 + ["extra"] * 16
    )

    protagonist_specs = [
        (
            "char_gm_001",
            "萧烬",
            "萧氏三少，三年前修为骤跌沦为笑柄，实则心性如铁。",
            "三年之约必亲手洗雪退婚之辱",
            "萧家落魄少年",
            "外冷内灼、隐忍筹谋",
            ["八极崩", "吸掌", "炎纹步"],
            ["重情义", "睚眦必报"],
            "realm_02",
            2,
            "loc_city_yan",
            "乌坦炎城",
            "fac_01",
            "旁系少爷",
            "黄金配角之首，实力决定话语权。",
            "重铸根基并于三年之期登临玄剑山门。",
            [("char_gm_002", -65, "当年悔婚伤我萧门颜面，今日必争高低。")],
        ),
        (
            "char_gm_002",
            "纳兰璃",
            "玄剑宗首席亲传女徒，天赋绝伦，受宗门长老寄予厚望。",
            "不甘沦为门阀联姻棋子，欲凭剑道自定终身",
            "玄剑宗少宗主候选",
            "孤高冷傲、外疏内坚",
            ["玄风剑诀", "御风破"],
            ["骄傲", "果决"],
            "realm_03",
            6,
            "loc_city_jian",
            "云岚剑都",
            "fac_02",
            "首席少宗",
            "强者自掌命运，宗门清誉重于儿女私情。",
            "在三年论剑前突破大炎师境。",
            [("char_gm_001", -30, "萧家少年的傲气颇为棘手，不可小觑。")],
        ),
    ]

    major_specs = [
        (
            "char_gm_003",
            "药尘子",
            "realm_08",
            4,
            "loc_site_02",
            "炎城后山林",
            "fac_03",
            "太上客卿",
            "灵体游师",
            "毒舌护短",
            ["骨灵火控"],
            "黑袍药师",
        ),
        (
            "char_gm_004",
            "萧厉",
            "realm_04",
            5,
            "loc_city_hei",
            "黑角乱市",
            "fac_01",
            "外派执事",
            "铁血二哥",
            "冷狠寡言",
            ["雷霆斩"],
            "墨影剑客",
        ),
        (
            "char_gm_005",
            "云韵长老",
            "realm_07",
            2,
            "loc_city_jian",
            "云岚剑都",
            "fac_02",
            "剑宗宗主",
            "绝代剑宗",
            "外冷内柔",
            ["风神吟"],
            None,
        ),
        (
            "char_gm_006",
            "雅妃",
            "realm_03",
            1,
            "loc_site_03",
            "乌坦拍卖场",
            "fac_09",
            "首席拍卖师",
            "八面玲珑",
            "精明长袖",
            ["鉴宝瞳"],
            None,
        ),
        (
            "char_gm_007",
            "法犸大师",
            "realm_06",
            3,
            "loc_city_yao",
            "百草药都",
            "fac_03",
            "药会会长",
            "五品丹宗",
            "慈祥睿智",
            ["百草融火"],
            None,
        ),
        (
            "char_gm_008",
            "墨锋",
            "realm_05",
            7,
            "loc_city_hei",
            "黑角乱市",
            "fac_05",
            "金面堂主",
            "暗影首徒",
            "阴骘果断",
            ["锁魂链"],
            None,
        ),
        (
            "char_gm_009",
            "海波东",
            "realm_06",
            8,
            "loc_city_sha",
            "赤沙哨城",
            "fac_06",
            "客座供奉",
            "玄冰老怪",
            "外淡内信",
            ["玄冰龙翔"],
            None,
        ),
        (
            "char_gm_010",
            "炎烈",
            "realm_06",
            2,
            "loc_site_23",
            "天焚总舵",
            "fac_04",
            "少阁主",
            "火宗骄子",
            "炽烈直爽",
            ["烈焰破军"],
            None,
        ),
        (
            "char_gm_011",
            "鲁大师",
            "realm_05",
            5,
            "loc_site_10",
            "天工锻炉",
            "fac_07",
            "首席匠师",
            "器道怪才",
            "痴迷造物",
            ["千机锻"],
            None,
        ),
        (
            "char_gm_012",
            "冰语仙子",
            "realm_07",
            6,
            "loc_city_shuang",
            "玄冰壁城",
            "fac_08",
            "圣女",
            "冰域传人",
            "沉静决绝",
            ["极寒星落"],
            None,
        ),
        (
            "char_gm_013",
            "幽冥骨老",
            "realm_07",
            4,
            "loc_site_20",
            "玄冥鬼窟",
            "fac_10",
            "左护法",
            "邪宗宿老",
            "狠辣多疑",
            ["万魂啸"],
            None,
        ),
        (
            "char_gm_014",
            "苏千院长",
            "realm_08",
            7,
            "loc_city_di",
            "炎京帝城",
            "fac_11",
            "内院大长老",
            "护校尊者",
            "威严公允",
            ["星辰封禁"],
            None,
        ),
    ]

    city_locs = [
        ("loc_city_yan", "乌坦炎城"),
        ("loc_city_jian", "云岚剑都"),
        ("loc_city_yao", "百草药都"),
        ("loc_city_hei", "黑角乱市"),
        ("loc_city_sha", "赤沙哨城"),
        ("loc_city_shuang", "玄冰壁城"),
        ("loc_city_di", "炎京帝城"),
    ]
    fac_ids = [f[0] for f in _faction_specs()]

    chars: list[Character] = []
    members_by_faction: dict[str, list[FactionMember]] = {fid: [] for fid in fac_ids}

    for (
        cid,
        name,
        origin,
        obsession,
        ident,
        temp,
        abils,
        traits,
        rid,
        sidx,
        lid,
        lname,
        fid,
        frank,
        wv,
        goal,
        rels,
    ) in protagonist_specs:
        realm_obj = power.realm_by_id(rid)
        assert realm_obj is not None
        chars.append(
            Character(
                id=cid,
                tier_level="protagonist",
                location=lname,
                location_id=lid,
                faction_ids=[fid],
                status=CharacterStatus(hp="健康", alive=True, debuffs=[]),
                inventory=[],
                immutable_core=ImmutableCore(
                    name=name,
                    origin=origin,
                    core_obsession=obsession,
                ),
                evolving_profile=EvolvingProfile(
                    identity=ident,
                    temperament=temp,
                    abilities=abils,
                    traits=traits,
                ),
                progression=Progression(
                    tier=power.format_realm_label(rid, sidx),
                    realm_id=rid,
                    stage_index=sidx,
                    exp_progress=35,
                    bottleneck=Bottleneck(
                        locked=False, requirement="锤炼实战悟破阶机缘"
                    ),
                ),
                cognitive_card=CognitiveCard(
                    subjective_worldview=wv,
                    current_goal=goal,
                ),
                relationships={
                    t_id: Relationship(trust=trust, impression=imp)
                    for t_id, trust, imp in rels
                },
                personas=[
                    Persona(
                        id=f"psn_{cid}_true",
                        display_name=name,
                        cover_story=ident,
                        is_true_identity=True,
                    )
                ],
                acquaintances={
                    t_id: Acquaintance(
                        persona_id=f"psn_{t_id}_true",
                        knows_true_identity=True,
                    )
                    for t_id, _, _ in rels
                },
                agenda=Agenda(
                    long_term_goal=goal,
                    location_intent_id=lid,
                ),
            )
        )
        members_by_faction[fid].append(
            FactionMember(character_id=cid, rank=frank, public=True)
        )

    for idx, (
        cid,
        name,
        rid,
        sidx,
        lid,
        lname,
        fid,
        frank,
        ident,
        temp,
        abils,
        alias_name,
    ) in enumerate(major_specs):
        personas = [
            Persona(
                id=f"psn_{cid}_true",
                display_name=name,
                cover_story=ident,
                is_true_identity=True,
            )
        ]
        if alias_name is not None:
            personas.append(
                Persona(
                    id=f"psn_{cid}_disguise",
                    display_name=alias_name,
                    cover_story="神秘行踪不定的黑袍人物",
                    is_true_identity=False,
                )
            )
        acqs: dict[str, Acquaintance] = {}
        if cid == "char_gm_003":
            # 萧烬知晓药尘子真身，纳兰璃仅识得外部化名
            acqs["char_gm_001"] = Acquaintance(
                persona_id="psn_char_gm_001_true",
                knows_true_identity=True,
            )
            acqs["char_gm_002"] = Acquaintance(
                persona_id="psn_char_gm_002_true",
                knows_true_identity=True,
            )
        chars.append(
            Character(
                id=cid,
                tier_level="major",
                location=lname,
                location_id=lid,
                faction_ids=[fid],
                status=CharacterStatus(hp="健康", alive=True, debuffs=[]),
                inventory=[],
                immutable_core=ImmutableCore(
                    name=name,
                    origin=f"出自{lname}的名门强手（第{idx + 1}号核心角色）",
                    core_obsession=f"维系{ident}的信念与未竞之愿",
                ),
                evolving_profile=EvolvingProfile(
                    identity=ident,
                    temperament=temp,
                    abilities=abils,
                    traits=["老辣", "审时度势"],
                ),
                progression=Progression(
                    tier=power.format_realm_label(rid, sidx),
                    realm_id=rid,
                    stage_index=sidx,
                    exp_progress=40,
                    bottleneck=Bottleneck(locked=False, requirement="寻找破境契机"),
                ),
                cognitive_card=CognitiveCard(
                    subjective_worldview="宗门兴衰皆系一念抉择。",
                    current_goal=f"稳固{lname}局势并关注异火传闻。",
                ),
                personas=personas,
                acquaintances=acqs,
                agenda=Agenda(
                    long_term_goal=f"推进{lname}事务与宗门筹备",
                    location_intent_id=lid,
                ),
            )
        )
        members_by_faction[fid].append(
            FactionMember(character_id=cid, rank=frank, public=alias_name is None)
        )

    # 再为萧烬建立对药尘子真身的认知记录（萧厉用化名见旁人）
    chars[0].acquaintances["char_gm_003"] = Acquaintance(
        persona_id="psn_char_gm_003_true",
        knows_true_identity=True,
    )
    chars[1].acquaintances["char_gm_003"] = Acquaintance(
        persona_id="psn_char_gm_003_disguise",
        knows_true_identity=False,
    )

    minor_surnames = [
        "萧战",
        "萧宁",
        "萧媚",
        "葛叶",
        "纳兰桀",
        "米特尔腾山",
        "柳翎",
        "若琳",
        "琥嘉",
        "白山",
        "吴昊",
        "小医仙",
        "青鳞",
        "穆力",
        "沙之佣兵甲",
        "墨承",
        "韩枫旧部",
        "风清儿",
        "林修崖",
        "紫妍",
        "金银二老左",
        "莫天行",
        "慕兰长老",
        "云棱",
        "玄冥白骨",
        "天工丁匠",
        "寒霜月弟子",
        "聚宝掌柜",
        "王庭校尉",
        "赤沙斥候",
    ]
    for i in range(46):
        seq = i + 15
        cid = f"char_gm_{seq:03d}"
        tier = tier_cycle[seq - 1]
        lid, lname = city_locs[i % len(city_locs)]
        fid = fac_ids[i % len(fac_ids)]
        if i < len(minor_surnames):
            cname = minor_surnames[i]
            rid = f"realm_0{(i % 5) + 2}"
            sidx = i % 7
            ident = "宗门中坚弟子"
            frank = "内门骨干"
        else:
            cname = f"炎域散修_{i - len(minor_surnames) + 1:02d}"
            rid = f"realm_0{(i % 3) + 1}"
            sidx = i % 5
            ident = "游方历练武徒"
            frank = "外围门人"
        chars.append(
            Character(
                id=cid,
                tier_level=tier,
                location=lname,
                location_id=lid,
                faction_ids=[fid] if tier != "extra" else [],
                status=CharacterStatus(hp="健康", alive=True, debuffs=[]),
                immutable_core=ImmutableCore(
                    name=cname,
                    origin=f"{lname}常驻人物",
                    core_obsession="在炎域弱肉强食中求得一线立足之地",
                ),
                evolving_profile=EvolvingProfile(
                    identity=ident,
                    temperament="谨慎务实",
                    abilities=["基础炎掌"],
                    traits=[],
                ),
                progression=Progression(
                    tier=power.format_realm_label(rid, sidx),
                    realm_id=rid,
                    stage_index=sidx,
                    exp_progress=15,
                    bottleneck=Bottleneck(locked=False, requirement="打磨基础"),
                ),
                cognitive_card=CognitiveCard(
                    subjective_worldview="明哲保身，静待风向。",
                    current_goal="安稳度日并留意城中动向。",
                ),
                personas=[
                    Persona(
                        id=f"psn_{cid}_true",
                        display_name=cname,
                        cover_story=ident,
                        is_true_identity=True,
                    )
                ],
                agenda=(
                    Agenda(long_term_goal="例行巡防", location_intent_id=lid)
                    if tier != "extra"
                    else None
                ),
            )
        )
        if tier != "extra":
            members_by_faction[fid].append(
                FactionMember(character_id=cid, rank=frank, public=True)
            )

    factions: list[Faction] = []
    for fid, fname, fdesc, hq, size_lv, top_rid, rels, goal in _faction_specs():
        top_realm = power.realm_by_id(top_rid)
        top_label = top_realm.name if top_realm else top_rid
        factions.append(
            Faction(
                id=fid,
                name=fname,
                description=fdesc,
                hq_location_id=hq,
                members=members_by_faction[fid],
                strength=FactionStrength(
                    top_realm_id=top_rid,
                    size_level=size_lv,
                    summary=f"镇派强手已达 {top_label}。",
                ),
                relations={k: v for k, v in rels},
                agenda=Agenda(long_term_goal=goal, location_intent_id=hq),
                tags=["builtin"],
            )
        )
    return chars, factions


def _build_items(chars: list[Character]) -> list[Item]:
    items_data: list[
        tuple[
            str, str, ItemKind, str | None, bool, str | None, str | None, str, list[str]
        ]
    ] = [
        (
            "item_gm_001",
            "青莲地心炎火种",
            "flame",
            "天火榜十九",
            True,
            None,
            "loc_site_15",
            "孕育于大地岩浆深处的青色莲火，极难驯服。",
            ["引燃万火"],
        ),
        (
            "item_gm_002",
            "骨灵冷火",
            "flame",
            "天火榜十一",
            True,
            "char_gm_003",
            None,
            "极寒与极热并存的白色幽炎，传自上古药宗。",
            ["冰火双炼"],
        ),
        (
            "item_gm_003",
            "陨落心炎幼种",
            "flame",
            "天火榜十四",
            True,
            None,
            "loc_site_17",
            "封印于天焚塔底的无形心火。",
            ["加速淬体"],
        ),
        (
            "item_gm_004",
            "海心炎残印",
            "flame",
            "天火榜十五",
            True,
            None,
            "loc_site_22",
            "大漠深井中遗留的一缕碧海神火余烬。",
            ["御水破邪"],
        ),
        (
            "item_gm_005",
            "纳戒古环",
            "artifact",
            "无品阶古宝",
            True,
            "char_gm_001",
            None,
            "表面看似普通黑铁的纳戒。",
            ["储物一立方"],
        ),
        (
            "item_gm_006",
            "玄剑古佩",
            "artifact",
            "玄阶高品",
            True,
            "char_gm_002",
            None,
            "玄剑宗亲传弟子腰间剑佩。",
            ["聚风御剑"],
        ),
        (
            "item_gm_007",
            "玄重玄铁尺",
            "artifact",
            "地阶初品",
            True,
            "char_gm_001",
            None,
            "通体黝黑沉重逾千斤的奇门重尺。",
            ["压制修为锤体"],
        ),
        (
            "item_gm_008",
            "天工皇级战傀图谱",
            "technique",
            "地阶中品",
            True,
            "char_gm_011",
            None,
            "记载古傀核心阵纹的金属卷轴。",
            ["推演高阶傀儡"],
        ),
        (
            "item_gm_009",
            "星辰聚气诀",
            "technique",
            "地阶高品",
            False,
            "char_gm_014",
            None,
            "星辰学院核心心法。",
            ["提升纳气效率"],
        ),
        (
            "item_gm_010",
            "寒霜冰凰印",
            "skill",
            "地阶中品",
            False,
            "char_gm_012",
            None,
            "寒霜宫镇教高阶斗技。",
            ["百丈冰封"],
        ),
        (
            "item_gm_011",
            "青莲聚灵丹",
            "pill",
            "五品",
            False,
            "char_gm_007",
            None,
            "助大炎师稳固破境灵丹。",
            ["灵漩扩张"],
        ),
        (
            "item_gm_012",
            "破厄圣丹",
            "pill",
            "六品",
            True,
            "char_gm_007",
            None,
            "可助灵王冲击灵皇瓶颈的绝世珍丹。",
            ["破壁晋皇"],
        ),
        (
            "item_gm_013",
            "紫晶源精",
            "material",
            "五阶",
            False,
            None,
            "loc_site_13",
            "蕴含狂暴火毒与精纯能量的晶核。",
            ["炼丹辅材"],
        ),
        (
            "item_gm_014",
            "玄冰龙髓",
            "material",
            "六阶",
            False,
            None,
            "loc_site_25",
            "极寒冰渊深处析出的晶莹龙髓。",
            ["冰系淬炼"],
        ),
        (
            "item_gm_015",
            "风极翼残骨",
            "material",
            "五阶",
            False,
            None,
            "loc_site_11",
            "上古风禽所留翼骨。",
            ["身法锻造"],
        ),
        (
            "item_gm_016",
            "拍卖行金卡",
            "treasure",
            "商会信物",
            False,
            "char_gm_006",
            None,
            "聚宝商盟最高贵宾凭证。",
            ["免除鉴宝手续费"],
        ),
        (
            "item_gm_017",
            "血炼暗印牌",
            "artifact",
            "玄阶",
            False,
            "char_gm_008",
            None,
            "暗影殿调遣死士的黑玉牌。",
            ["传讯暗桩"],
        ),
        (
            "item_gm_018",
            "大漠蛇纹残图",
            "treasure",
            "残片",
            True,
            "char_gm_009",
            None,
            "标记赤沙古殿入口的羊皮卷半张。",
            ["定位古井"],
        ),
        (
            "item_gm_019",
            "火莲莲子",
            "material",
            "奇珍",
            False,
            None,
            "loc_site_16",
            "地火旁边伴生的赤色莲子。",
            ["中和丹毒"],
        ),
        (
            "item_gm_020",
            "百炼铁锤",
            "artifact",
            "玄阶",
            False,
            "char_gm_011",
            None,
            "天工匠师打磨奇兵的特制工具。",
            ["提升锻兵成色"],
        ),
    ]
    # 补充 10 件制式关键物品达到 30 件以上
    for i in range(1, 11):
        idx = 20 + i
        holder = chars[14 + i].id if i % 2 == 0 else None
        loc = None if holder else f"loc_site_{(i % 10) + 1:02d}"
        items_data.append(
            (
                f"item_gm_{idx:03d}",
                f"炎域备战丹匣_{i:02d}",
                "pill",
                "三品",
                False,
                holder,
                loc,
                f"各宗派储备的疗伤聚气丹匣编号 {i:02d}。",
                ["快速回气"],
            )
        )

    items = [
        Item(
            id=iid,
            name=name,
            kind=kind,
            grade=grade,
            unique=unique,
            holder_character_id=holder,
            location_id=loc,
            public_description=desc,
            effects=effects,
        )
        for iid, name, kind, grade, unique, holder, loc, desc, effects in items_data
    ]
    by_char: dict[str, list[str]] = {}
    for it in items:
        if it.holder_character_id:
            by_char.setdefault(it.holder_character_id, []).append(it.id)
    for ch in chars:
        ch.item_ids = by_char.get(ch.id, [])
    return items


def _build_facts(chars: list[Character]) -> list[Fact]:
    # 22 条严格隔离的秘密/受限事实（含 6 条 critical，关键词不入公开背景）
    raw_facts: list[
        tuple[str, str, list[str], list[str], list[str], bool, str | None]
    ] = [
        (
            "fact_gm_001",
            "secret",
            "萧烬纳戒中寄居药尘子残魂并吞噬了其三年炎气",
            ["char_gm_001", "char_gm_003"],
            ["char_gm_001", "char_gm_003"],
            ["药尘子残魂", "纳戒寄居"],
            True,
            "char_gm_003",
        ),
        (
            "fact_gm_002",
            "secret",
            "萧氏祖传玄玉实为远古斗帝八族信物之一",
            ["char_gm_001", "fac_01"],
            ["char_gm_003"],
            ["斗帝八族信物", "祖传玄玉"],
            True,
            None,
        ),
        (
            "fact_gm_003",
            "secret",
            "萧烬所修暗诀可借吞噬多种异火而无限进化功法品阶",
            ["char_gm_001"],
            ["char_gm_001", "char_gm_003"],
            ["吞噬异火进化", "焚诀噬火"],
            True,
            None,
        ),
        (
            "fact_gm_004",
            "secret",
            "药尘子遭背叛徒弟出卖给暗影殿才陨落成魂体",
            ["char_gm_003", "fac_05"],
            ["char_gm_003", "char_gm_001"],
            ["欺师出卖魂殿"],
            True,
            None,
        ),
        (
            "fact_gm_005",
            "secret",
            "纳兰璃当年退婚部分源于暗影殿对玄剑宗施加的暗中要挟",
            ["char_gm_002", "fac_02", "fac_05"],
            ["char_gm_005"],
            ["暗影要挟退婚"],
            True,
            None,
        ),
        (
            "fact_gm_006",
            "secret",
            "天焚炼气塔地底心炎封印已出现三寸裂隙将在年内反扑",
            ["fac_11", "loc_site_17"],
            ["char_gm_014"],
            ["塔底心炎裂隙"],
            True,
            None,
        ),
        (
            "fact_gm_007",
            "secret",
            "黑袍药师的真正身份正是当年名震大陆的药尘子",
            ["char_gm_003"],
            ["char_gm_001", "char_gm_003"],
            ["黑袍真身药尘"],
            False,
            "char_gm_003",
        ),
        (
            "fact_gm_008",
            "secret",
            "墨影剑客实际是萧家二哥萧厉在黑角乱市潜伏的情报身份",
            ["char_gm_004", "fac_01"],
            ["char_gm_001", "char_gm_004"],
            ["墨影实为萧厉"],
            False,
            "char_gm_004",
        ),
        (
            "fact_gm_009",
            "restricted",
            "海波东封印受损前曾是灵皇巅峰强手",
            ["char_gm_009"],
            ["char_gm_009", "char_gm_006"],
            ["灵皇修为被封"],
            False,
            None,
        ),
        (
            "fact_gm_010",
            "secret",
            "聚宝商盟在炎京王庭背后暗中囤积半数六阶魔核",
            ["fac_09", "fac_12"],
            ["char_gm_006"],
            ["商盟暗囤魔核"],
            False,
            None,
        ),
        (
            "fact_gm_011",
            "secret",
            "炎神古殿遗址的青莲火井下方镇压着九幽炎脉母源",
            ["loc_site_15", "item_gm_001"],
            ["char_gm_003"],
            ["九幽炎脉母源"],
            False,
            None,
        ),
        (
            "fact_gm_012",
            "secret",
            "万药谷长老会内部已有两人与玄冥教私通倒卖药方",
            ["fac_03", "fac_10"],
            ["char_gm_007"],
            ["药谷内鬼倒方"],
            False,
            None,
        ),
        (
            "fact_gm_013",
            "secret",
            "冰语仙子天生厄难冰体若无六品破厄圣丹三年内必寒毒蚀心",
            ["char_gm_012"],
            ["char_gm_012", "char_gm_007"],
            ["厄难冰体寒毒"],
            False,
            None,
        ),
        (
            "fact_gm_014",
            "restricted",
            "天工坊铸造的皇级战傀需用六阶风魔核才能激活灵智",
            ["fac_07", "item_gm_008"],
            ["char_gm_011"],
            ["六阶风核启灵"],
            False,
            None,
        ),
        (
            "fact_gm_015",
            "secret",
            "古墓雪窟深处沉睡着十万年前斗圣残躯遗骸",
            ["loc_site_27"],
            ["char_gm_012", "char_gm_014"],
            ["雪窟古圣遗骸"],
            False,
            None,
        ),
        (
            "fact_gm_016",
            "secret",
            "赤沙哨城那半张蛇纹残图实为进入炎神古殿的核心钥匙",
            ["item_gm_018", "loc_site_15"],
            ["char_gm_009"],
            ["蛇图乃古殿钥匙"],
            False,
            None,
        ),
        (
            "fact_gm_017",
            "secret",
            "暗影殿已在乌坦炎城周边潜伏三名大炎师密探监视萧家",
            ["fac_05", "fac_01"],
            ["char_gm_008", "char_gm_004"],
            ["乌坦三名暗探"],
            False,
            None,
        ),
        (
            "fact_gm_018",
            "secret",
            "玄剑宗云韵宗主昔年曾欠药尘子一位故友救命因果",
            ["char_gm_005", "char_gm_003"],
            ["char_gm_005"],
            ["云韵昔年因果"],
            False,
            None,
        ),
        (
            "fact_gm_019",
            "restricted",
            "紫晶矿洞深处的紫火并非凡火而是地脉灵萃孕育的伴生火晶",
            ["loc_site_13"],
            ["char_gm_010"],
            ["洞底伴生火晶"],
            False,
            None,
        ),
        (
            "fact_gm_020",
            "secret",
            "玄冥骨老偷练禁法需要收集百名大炎师精血重塑骨胎",
            ["char_gm_013", "fac_10"],
            ["char_gm_013", "char_gm_008"],
            ["百师精血骨胎"],
            False,
            None,
        ),
        (
            "fact_gm_021",
            "secret",
            "炎京王庭皇室其实握有一道可暂时镇压天焚心炎的皇极金印",
            ["fac_12", "fac_11"],
            ["char_gm_014"],
            ["皇极金印镇火"],
            False,
            None,
        ),
        (
            "fact_gm_022",
            "secret",
            "天焚阁少阁主炎烈身怀远古火灵战体尚未彻底觉醒",
            ["char_gm_010", "fac_04"],
            ["char_gm_010"],
            ["火灵战体未觉"],
            False,
            None,
        ),
    ]
    valid_char_ids = {c.id for c in chars}
    return [
        Fact(
            id=fid,
            secrecy=secrecy,  # type: ignore[arg-type]
            content=content,
            subject_ids=subs,
            known_by=[kid for kid in knowers if kid in valid_char_ids],
            known_by_factions=[],
            keywords=kws,
            critical=crit,
            identity_target_character_id=id_target,
        )
        for fid, secrecy, content, subs, knowers, kws, crit, id_target in raw_facts
    ]


def build_grand_martial_fixture(target_dir: Path | None = None) -> Path:
    root = target_dir or (BACKEND_ROOT / "fixtures" / "grand_martial")
    if root.exists():
        import shutil

        shutil.rmtree(root)

    state = StateManager(root)
    state.ensure_dirs()
    state.ensure_manifest()

    power = _build_power_system()
    locations = _build_locations()
    chars, factions = _build_characters_and_factions(power)
    items = _build_items(chars)
    facts = _build_facts(chars)

    initial_events = [
        WorldEvent(
            id="evt_gm_0001",
            day=1,
            kind="scene_summary",
            summary="三年前纳兰璃赴乌坦炎城当众立下三年之约，萧烬于演武场立誓登门洗雪前耻。",
            participant_ids=["char_gm_001", "char_gm_002"],
            location_id="loc_site_01",
            fact_ids=[],
        ),
        WorldEvent(
            id="evt_gm_0002",
            day=1,
            kind="sim_step",
            summary="萧烬在后山林苦修不辍，修为重回聚炎境初阶并准备南下历练。",
            participant_ids=["char_gm_001"],
            location_id="loc_site_02",
            fact_ids=[],
        ),
        WorldEvent(
            id="evt_gm_0003",
            day=1,
            kind="sim_step",
            summary="百草药都筹备新一届炼药大比，聚宝商盟放出赤沙古殿流火传闻。",
            participant_ids=["char_gm_006", "char_gm_007"],
            location_id="loc_city_yao",
            fact_ids=[],
        ),
    ]

    # 让主要角色持有对初始事件的主观 MemoryRef（不含任何秘密剧透）
    chars[0].memories.append(
        MemoryRef(
            event_id="evt_gm_0001",
            note="三年演武之约是我立身炎域的起点，绝不退缩。",
            importance=5,
            pinned=True,
        )
    )
    chars[0].core_commitments = ["于三年期满之日亲赴云岚剑都履行演武之约。"]
    chars[1].memories.append(
        MemoryRef(
            event_id="evt_gm_0001",
            note="此约关乎玄剑宗体面，三年后必当全力以赴。",
            importance=5,
            pinned=True,
        )
    )

    volumes = VolumeLibrary(
        volumes=[
            Volume(
                id="vol_01",
                title="第一卷·炎城风起",
                synopsis="三年之约倒计时下，少年自边城崛起，遍历丹会荒漠终赴玄剑山巅。",
                arcs=[
                    Arc(
                        id="arc_01",
                        title="一、边城淬火",
                        status="active",
                        synopsis="乌坦炎城风云初动，萧烬重铸根基并于后山、商行筹措丹药资粮。",
                    ),
                    Arc(
                        id="arc_02",
                        title="二、炽原寻炎",
                        status="planned",
                        synopsis="南离赤沙与百草药都双线交织，各派齐聚炎神古殿争夺地心青莲火。",
                    ),
                    Arc(
                        id="arc_03",
                        title="三、三年论剑",
                        status="planned",
                        synopsis="期满登临云岚剑都青云演武殿，新仇旧怨与暗影阴谋一朝清算。",
                    ),
                ],
            )
        ]
    )

    commitments = [
        Commitment(
            id="cmt_01",
            title="三年演武之约",
            party_ids=["char_gm_001", "char_gm_002"],
            deadline_day=90,
            warn_days_before=10,
            stakes="输家须公开认输退步，胜者将重塑东荒年轻一辈名次。",
            location_id="loc_site_06",
            status="pending",
            created_day=1,
        ),
        Commitment(
            id="cmt_02",
            title="万药鼎阁论丹约",
            party_ids=["char_gm_007", "fac_03"],
            deadline_day=45,
            warn_days_before=7,
            stakes="胜出者可借五品聚灵丹与古炉炼丹名额。",
            location_id="loc_site_08",
            status="pending",
            created_day=1,
        ),
        Commitment(
            id="cmt_03",
            title="黑角乱市密约",
            party_ids=["char_gm_001", "char_gm_004"],
            deadline_day=60,
            warn_days_before=7,
            stakes="清剿乌坦周边可疑密探，查明暗影殿动向。",
            location_id="loc_city_hei",
            secrecy_fact_id="fact_gm_017",
            status="pending",
            created_day=1,
        ),
    ]

    threads = [
        Thread(
            id="thr_01",
            title="三年之约的真正起因",
            description="表面退婚羞辱背后究竟是谁在推动玄剑宗施压。",
            planted_event_id="evt_gm_0001",
            arc_id="arc_01",
            secrecy_fact_id="fact_gm_005",
            status="planted",
        ),
        Thread(
            id="thr_02",
            title="青莲地心火流落南离",
            description="大漠异象频现，诸方宗门纷纷向塔戈尔与赤沙哨城调兵。",
            planted_event_id="evt_gm_0003",
            arc_id="arc_02",
            secrecy_fact_id="fact_gm_011",
            status="planted",
        ),
        Thread(
            id="thr_03",
            title="边城少年骤跌之谜",
            description="昔日少年三年功力停滞的真正根源尚待大白于天下。",
            planted_event_id="evt_gm_0001",
            arc_id="arc_01",
            secrecy_fact_id="fact_gm_001",
            status="planted",
        ),
    ]

    world = World(
        meta=WorldMeta(
            title="焚天炎域录",
            tone="东方玄幻群像、恩怨分明、实力与筹谋并重、低机械降神",
            theme="废柴逆袭与百家宗门暗流交织的热血长卷",
        ),
        world_rules=(
            "焚天炎域实行十重炎阶，炼药师与异火稀有尊贵。越阶搏杀需依仗绝学、"
            "环境或异火奇物，严禁毫无代价的瞬间暴涨。"
        ),
        character_rules_summary=(
            "此方天地以斗炎淬体分高下，共有淬体至炎帝十重境界。同门宗派与拍卖行"
            "各有规矩，身外玄器丹药易引起窥伺。"
        ),
        clock=WorldClock(current_day=1, time_desc="第1天 辰时"),
        macro_state=MacroState(
            factions={
                "萧氏宗族": "边城昔日大族，近年式微。",
                "玄剑宗": "东荒剑道第一大宗。",
            },
            public_rumors=[
                RumorItem(
                    id="rumor_gm_01",
                    content="传言三年后云岚剑都青云演武殿将举行一场万众瞩目的年轻宗师对决。",
                    created_day=1,
                    expires_day=95,
                ),
                RumorItem(
                    id="rumor_gm_02",
                    content="南离赤沙商道近来热度异常，似有稀有灵火出世先兆。",
                    created_day=1,
                    expires_day=60,
                ),
            ],
        ),
    )

    lorebook = Lorebook(
        entries=[
            LoreEntry(
                id="lore_gm_01",
                title="炎域十重境界纲要",
                keywords=["淬体境", "聚炎境", "大炎师", "灵宗", "灵皇", "炎帝"],
                content="焚天大陆以炎阶十重定尊卑，每重细分为一至九阶，灵宗方可踏空。",
                tags=["规则"],
            ),
            LoreEntry(
                id="lore_gm_02",
                title="东荒乌坦与三年约",
                keywords=["乌坦炎城", "萧氏", "玄剑宗", "三年之约"],
                content="玄剑宗名满东荒，数年前与边城萧氏解除婚约后立下三年演武之期。",
                tags=["风物"],
            ),
            LoreEntry(
                id="lore_gm_03",
                title="天火榜传说",
                keywords=["天火榜", "异火", "青莲地心炎", "陨落心炎"],
                content="天地孕育奇火二十三种，炼药师若得一缕火种便足以脱胎换骨。",
                tags=["奇物"],
            ),
        ]
    )

    presets = ScenePresetLibrary(
        presets=[
            ScenePreset(
                id="preset_gm_01",
                name="坊市争药",
                description="萧烬与玄剑宗外门弟子在聚宝商盟分楼竞拍同一株灵草。",
                mode="NORMAL",
                location="乌坦拍卖场",
                participant_ids=["char_gm_001", "char_gm_006", "char_gm_015"],
                initial_conflict="一株稀缺紫灵芝现世，多方买家针锋相对。",
            ),
            ScenePreset(
                id="preset_gm_02",
                name="塔戈尔古井探幽",
                description="赤沙荒漠地热骤升，几方人马于废井前对峙。",
                mode="DUNGEON",
                location="青莲火井",
                participant_ids=["char_gm_001", "char_gm_009", "char_gm_010"],
                initial_conflict="地下炙流随时喷发，谁先探井成为焦点。",
                hidden_truth="地底九幽火脉即将短暂苏醒。",
                secret_keywords=["九幽炎脉母源"],
            ),
        ]
    )

    _dump_json(root / "world.json", world.model_dump(mode="json"))
    _dump_json(root / "power_system.json", power.model_dump(mode="json"))
    _dump_json(root / "lorebook.json", lorebook.model_dump(mode="json"))
    _dump_json(root / "timeline.json", Timeline().model_dump(mode="json"))
    _dump_json(root / "scene_presets.json", presets.model_dump(mode="json"))

    for loc in locations:
        _dump_json(root / "locations" / f"{loc.id}.json", loc.model_dump(mode="json"))
    for fac in factions:
        _dump_json(root / "factions" / f"{fac.id}.json", fac.model_dump(mode="json"))
    for it in items:
        _dump_json(root / "items" / f"{it.id}.json", it.model_dump(mode="json"))
    for ch in chars:
        _dump_json(root / "characters" / f"{ch.id}.json", ch.model_dump(mode="json"))
    for fact in facts:
        _dump_json(root / "facts" / f"{fact.id}.json", fact.model_dump(mode="json"))
    _dump_json(
        root / "events" / "chunk_000001.json",
        EventChunk(chunk_index=1, events=initial_events).model_dump(mode="json"),
    )
    _dump_json(
        root / "narrative" / "volumes.json",
        volumes.model_dump(mode="json"),
    )
    for cmt in commitments:
        _dump_json(
            root / "narrative" / "commitments" / f"{cmt.id}.json",
            cmt.model_dump(mode="json"),
        )
    for thr in threads:
        _dump_json(
            root / "narrative" / "threads" / f"{thr.id}.json",
            thr.model_dump(mode="json"),
        )

    manifest_path = root / "manifest.json"
    _dump_json(
        manifest_path,
        {
            "schema_version": SCHEMA_VERSION,
            "app_version": APP_VERSION,
            "revision": 1,
            "migration_notes": [],
        },
    )

    # 校验构建出来的大世界完全通过引用完整性与模型反序列化
    reloaded = StateManager(root)
    reloaded.ensure_dirs()
    reloaded._validate_referential_integrity_locked(  # noqa: SLF001
        state_writes_check(reloaded)
    )

    if target_dir is None:
        tpl_manifest_path = BACKEND_ROOT / "fixtures" / "grand_martial_template.json"
        _dump_json(
            tpl_manifest_path,
            {
                "id": "grand_martial",
                "name": "焚天炎域录",
                "description": (
                    "原创东方玄幻大世界（V2.0 量级内置剧本）：10 重炎阶、"
                    "42 地域、12 宗门、60 角色、30 异宝、22 秘密事实，1 卷 3 弧线开局。"
                ),
                "schema_version": SCHEMA_VERSION,
                "source_app_version": APP_VERSION,
                "created_at": "2026-12-09T00:00:00Z",
                "tags": ["grand_world", "xianxia", "martial", "builtin"],
                "builtin": True,
            },
        )
    return root


def state_writes_check(state: StateManager) -> Any:
    from app.core.state_manager import StateWrites

    return StateWrites(
        volumes=state.load_volumes(),
        characters=state.list_characters(),
    )


if __name__ == "__main__":
    out_dir = build_grand_martial_fixture()
    print(f"Built grand_martial fixture at {out_dir}")
