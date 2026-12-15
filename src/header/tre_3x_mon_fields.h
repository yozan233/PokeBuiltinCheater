#ifndef CHEATER_TRE_3X_MON_FIELDS_H
#define CHEATER_TRE_3X_MON_FIELDS_H

/* Linker scalar symbols: their addresses are native field IDs, not RAM.
 * Every field must be reviewed in the target ROM. No legacy-ID fallback.
 * Only fields used by TRE UI calls are mapped here. CopyMonData preserves
 * the entire payload directly and does not need individual field IDs.
 */
extern const u8 TRE3_ATTR_PID[];
extern const u8 TRE3_ATTR_TID[];
extern const u8 TRE3_ATTR_NAME[];
extern const u8 TRE3_ATTR_FONT_LANG[];
extern const u8 TRE3_ATTR_OT_NAME[];
extern const u8 TRE3_ATTR_SPECIES[];
extern const u8 TRE3_ATTR_ATTACK_1[];
extern const u8 TRE3_ATTR_ATTACK_2[];
extern const u8 TRE3_ATTR_ATTACK_3[];
extern const u8 TRE3_ATTR_ATTACK_4[];
extern const u8 TRE3_ATTR_EXP[];
extern const u8 TRE3_ATTR_HP_EV[];
extern const u8 TRE3_ATTR_ATTACK_EV[];
extern const u8 TRE3_ATTR_DEFENCE_EV[];
extern const u8 TRE3_ATTR_SPEED_EV[];
extern const u8 TRE3_ATTR_SP_ATTACK_EV[];
extern const u8 TRE3_ATTR_SP_DEFENCE_EV[];
extern const u8 TRE3_ATTR_HAPPINESS[];
extern const u8 TRE3_ATTR_POKERUS[];
extern const u8 TRE3_ATTR_CATCH_LOCATION[];
extern const u8 TRE3_ATTR_CATCH_LVL[];
extern const u8 TRE3_ATTR_POKEBALL[];
extern const u8 TRE3_ATTR_HP_IV[];
extern const u8 TRE3_ATTR_ATTACK_IV[];
extern const u8 TRE3_ATTR_DEFENCE_IV[];
extern const u8 TRE3_ATTR_SPEED_IV[];
extern const u8 TRE3_ATTR_SPECIAL_ATTACK_IV[];
extern const u8 TRE3_ATTR_SPECIAL_DEFENCE_IV[];
extern const u8 TRE3_ATTR_IS_EGG[];
extern const u8 TRE3_ATTR_ABILITY_BIT[];
extern const u8 TRE3_ATTR_LEVEL[];
extern const u8 TRE3_ATTR_SPECIES_2[];
extern const u8 TRE3_ATTR_OBEDIENCE[];

static u32 Tre3MonField(u8 request)
{
    /* Index by the legacy UI request. Scalar symbol values are field IDs;
     * explicit sentinels distinguish unused entries from valid PID zero. */
    static const u32 fields[ATTR_OBEDIENCE + 1] =
    {
        [ATTR_PID] = (u32)TRE3_ATTR_PID,
        [ATTR_TID] = (u32)TRE3_ATTR_TID,
        [ATTR_NAME] = (u32)TRE3_ATTR_NAME,
        [ATTR_FONT_LANG] = (u32)TRE3_ATTR_FONT_LANG,
        [ATTR_OT_NAME] = (u32)TRE3_ATTR_OT_NAME,
        [ATTR_SPECIES] = (u32)TRE3_ATTR_SPECIES,
        [ATTR_ATTACK_1] = (u32)TRE3_ATTR_ATTACK_1,
        [ATTR_ATTACK_2] = (u32)TRE3_ATTR_ATTACK_2,
        [ATTR_ATTACK_3] = (u32)TRE3_ATTR_ATTACK_3,
        [ATTR_ATTACK_4] = (u32)TRE3_ATTR_ATTACK_4,
        [ATTR_EXP] = (u32)TRE3_ATTR_EXP,
        [ATTR_HP_EV] = (u32)TRE3_ATTR_HP_EV,
        [ATTR_ATTACK_EV] = (u32)TRE3_ATTR_ATTACK_EV,
        [ATTR_DEFENCE_EV] = (u32)TRE3_ATTR_DEFENCE_EV,
        [ATTR_SPEED_EV] = (u32)TRE3_ATTR_SPEED_EV,
        [ATTR_SP_ATTACK_EV] = (u32)TRE3_ATTR_SP_ATTACK_EV,
        [ATTR_SP_DEFENCE_EV] = (u32)TRE3_ATTR_SP_DEFENCE_EV,
        [ATTR_HAPPINESS] = (u32)TRE3_ATTR_HAPPINESS,
        [ATTR_POKERUS] = (u32)TRE3_ATTR_POKERUS,
        [ATTR_CATCH_LOCATION] = (u32)TRE3_ATTR_CATCH_LOCATION,
        [ATTR_CATCH_LVL] = (u32)TRE3_ATTR_CATCH_LVL,
        [ATTR_POKEBALL] = (u32)TRE3_ATTR_POKEBALL,
        [ATTR_HP_IV] = (u32)TRE3_ATTR_HP_IV,
        [ATTR_ATTACK_IV] = (u32)TRE3_ATTR_ATTACK_IV,
        [ATTR_DEFENCE_IV] = (u32)TRE3_ATTR_DEFENCE_IV,
        [ATTR_SPEED_IV] = (u32)TRE3_ATTR_SPEED_IV,
        [ATTR_SPECIAL_ATTACK_IV] = (u32)TRE3_ATTR_SPECIAL_ATTACK_IV,
        [ATTR_SPECIAL_DEFENCE_IV] = (u32)TRE3_ATTR_SPECIAL_DEFENCE_IV,
        [ATTR_IS_EGG] = (u32)TRE3_ATTR_IS_EGG,
        [ATTR_ABILITY_BIT] = (u32)TRE3_ATTR_ABILITY_BIT,
        [ATTR_LEVEL] = (u32)TRE3_ATTR_LEVEL,
        [ATTR_SPECIES_2] = (u32)TRE3_ATTR_SPECIES_2,
        [ATTR_OBEDIENCE] = (u32)TRE3_ATTR_OBEDIENCE,
        /* Unused/reserved requests remain unmapped. */
        [0x04] = 0x100, [0x05] = 0x100, [0x06] = 0x100,
        [0x08] = 0x100, [0x09] = 0x100, [0x0A] = 0x100,
        [0x0C] = 0x100, [0x11] = 0x100, [0x12] = 0x100,
        [0x13] = 0x100, [0x14] = 0x100, [0x15] = 0x100,
        [0x16] = 0x100, [0x17] = 0x100, [0x18] = 0x100,
        [0x21] = 0x100, [0x25] = 0x100, [0x2F] = 0x100,
        [0x30] = 0x100, [0x31] = 0x100, [0x32] = 0x100,
        [0x33] = 0x100, [0x34] = 0x100, [0x35] = 0x100,
        [0x36] = 0x100, [0x37] = 0x100, [0x39] = 0x100,
        [0x3A] = 0x100, [0x3B] = 0x100, [0x3C] = 0x100,
        [0x3D] = 0x100, [0x3E] = 0x100, [0x3F] = 0x100,
        [0x40] = 0x100, [0x42] = 0x100, [0x43] = 0x100,
        [0x44] = 0x100, [0x45] = 0x100, [0x46] = 0x100,
        [0x47] = 0x100, [0x48] = 0x100, [0x49] = 0x100,
        [0x4A] = 0x100, [0x4B] = 0x100, [0x4C] = 0x100,
        [0x4D] = 0x100, [0x4E] = 0x100, [0x4F] = 0x100,
    };

    if (request >= sizeof(fields) / sizeof(fields[0]))
        return 0x100;
    return fields[request];
}

#endif
