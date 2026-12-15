#ifndef CHEATER_TRE_3X_H
#define CHEATER_TRE_3X_H

/* Dragonsden TRE 3.0.1 / 3.0.4 / 3.0.5 / 3.0.6 / 3.0.7 / 3.0.8 / 3.0.9 / 3.1 / 3.1-rev1, inspected in the supplied ROMs.
 * Include after data.h. These offsets are not a generic expansion layout.
 */
#define TRE3_SPECIES_SIZE 0xA8
#define TRE3_ITEM_SIZE 0x2C
#define TRE3_MOVE_SIZE 0x3C
#define TRE3_SPECIES_NAME_OFFSET 0x2C
#define TRE3_SPECIES_ABILITY_OFFSET 0x18
#define TRE3_SPECIES_FRONT_PIC_OFFSET 0x58
#define TRE3_SPECIES_PALETTE_OFFSET 0x60
#define TRE3_SPECIES_SHINY_PALETTE_OFFSET 0x64
#define TRE3_ITEM_NAME_OFFSET 0x14
#define TRE3_ITEM_PIC_OFFSET 0x24
#define TRE3_ITEM_PALETTE_OFFSET 0x28
#define TRE3_NATURE_SIZE 20
#define TRE3_NATURE_COUNT 25

/* Absolute linker values from this ROM's mapping, not addresses to read.
 * Include slot zero and reserved/unnamed slots inside the native tables. */
extern const u8 ITEM_TABLE_COUNT[];
extern const u8 SPECIES_TABLE_COUNT[];
extern const u8 MOVE_TABLE_COUNT[];

static inline u32 Tre3SpeciesTableCount(void)
{
    return (u32)SPECIES_TABLE_COUNT;
}

static inline u32 Tre3MoveTableCount(void)
{
    return (u32)MOVE_TABLE_COUNT;
}

static inline u32 Tre3ItemTableCount(void)
{
    return (u32)ITEM_TABLE_COUNT;
}

static inline bool8 Tre3RomRange(const void *data, u32 size)
{
    u32 address = (u32)data;
    return address >= 0x08000000 && address < 0x0A000000
        && size <= 0x0A000000 - address;
}

static inline u8 *Tre3SpeciesRecord(u16 species)
{
    return (u8 *)(gSpeciesInfoPtr[0] + species * TRE3_SPECIES_SIZE);
}

static inline u8 *Tre3ItemRecord(u16 item)
{
    return (u8 *)(gItemsPtr[0] + item * TRE3_ITEM_SIZE);
}

static inline u8 *Tre3MoveRecord(u16 move)
{
    return (u8 *)(gBattleMovesPtr[0] + move * TRE3_MOVE_SIZE);
}

/* Zero-filled species/item slots exist inside these tables. */
static inline u8 *Tre3Name(u8 *name, u8 capacity)
{
    static const u8 emptyName[] = {0xFF};
    if (Tre3RomRange(name, capacity))
        for (u8 i = 0; i < capacity; i++)
            if (name[i] == 0xFF)
                return name;
    return (u8 *)emptyName;
}

static inline u8 *Tre3NatureName(u8 nature)
{
    if (nature >= TRE3_NATURE_COUNT)
        return Tre3Name((u8 *)0, 1);
    const u8 *record = gNatureInfo + nature * TRE3_NATURE_SIZE;
    if (!Tre3RomRange(record, TRE3_NATURE_SIZE))
        return Tre3Name((u8 *)0, 1);
    return Tre3Name(*(u8 * const *)record, 25);
}

static inline u16 Tre3SpeciesAbility(u16 species, u8 slot)
{
    if (slot >= 3)
        return 0;
    return ((u16 *)(Tre3SpeciesRecord(species) + TRE3_SPECIES_ABILITY_OFFSET))[slot];
}

static inline u16 Tre3MoveAttribute(u16 move, u8 attribute)
{
    u8 *record = Tre3MoveRecord(move);
    u16 typeCategoryPower = *(u16 *)(record + 0x0A);
    switch (attribute)
    {
    case 0: return *(u16 *)(record + 8);
    case 1: return typeCategoryPower >> 7;
    case 2: return typeCategoryPower & 0x1F;
    case 3: return record[0x0C] & 0x7F;
    case 4: return record[0x0E];
    default: return 0;
    }
}

#endif
