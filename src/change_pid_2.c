#include "header/data.h"

extern struct Pokemon *getCurrentPlayerParty();
extern u32 GetMonData(struct Pokemon* poke_address, u8 request, const void* data);
u32 CreateShinyPid(u8 nature, u8 gender, u16 species, u32 TiD);

#define BIC(value, bit)(value & (~(bit)))

u8 CalcGender(u16 species, u32 personality){
    return GetGenderFromSpeciesAndPersonality(species, personality);
}

u8 CalcNature(u32 pid){
    return umodsi3(pid, 25);
}

u16 Random16(){
    return Random();
}

u32 Random32(){
    return Random() | (Random() << 0x10);
}

bool8 CheckNotNatureGender(u32 pid,u16 species,u8 nature,u8 gender){
    if (nature != CalcNature(pid))
        return TRUE;

    if (gender != CalcGender(species,pid))
        return TRUE;

    return FALSE;
}

#ifdef TRE_3X
/* Logical substruct -> physical slot, verified in all three supplied ROMs.
 * The columns are selected by PID % 24; each substruct occupies 12 bytes.
 */
static const u8 sTre3SubstructOffsets[4][24] =
{
    {0, 0, 0, 0, 0, 0, 1, 1, 2, 3, 2, 3, 1, 1, 2, 3, 2, 3, 1, 1, 2, 3, 2, 3},
    {1, 1, 2, 3, 2, 3, 0, 0, 0, 0, 0, 0, 2, 3, 1, 1, 3, 2, 2, 3, 1, 1, 3, 2},
    {2, 3, 1, 1, 3, 2, 2, 3, 1, 1, 3, 2, 0, 0, 0, 0, 0, 0, 3, 2, 3, 2, 1, 1},
    {3, 2, 3, 2, 1, 1, 3, 2, 3, 2, 1, 1, 3, 2, 3, 2, 1, 1, 0, 0, 0, 0, 0, 0},
};

static u32 Tre3ReadMonWord(const u8 *data)
{
    return (u32)data[0] | ((u32)data[1] << 8)
        | ((u32)data[2] << 16) | ((u32)data[3] << 24);
}

static void Tre3WriteMonWord(u8 *data, u32 value)
{
    for (u8 i = 0; i < 4; i++)
        data[i] = (u8)(value >> (i * 8));
}

bool8 CopyMonData(struct Pokemon *dest, struct Pokemon *src)
{
    u8 copied[0x64];
    u8 substructs[4][12];
    if (!dest || !src || gDataSizeConfig.monDataSize != sizeof(copied))
        return FALSE;

    /* Preserve the requested destination IDs and all other source bytes,
     * including extended names, unknown packed fields and the party tail.
     * Work on a snapshot so rejection never changes either Pokemon.
     */
    u32 newPid = Tre3ReadMonWord((u8 *)dest);
    u32 newTid = Tre3ReadMonWord((u8 *)dest + 4);
    memcpy(copied, src, sizeof(copied));
    u32 oldPid = Tre3ReadMonWord(copied);
    u16 checksum = (u16)((u16)copied[0x1C] | ((u16)copied[0x1D] << 8));
    DecryptBoxMon(copied);
    if ((copied[0x13] & 1) || checksum != CalculateBoxMonChecksum(copied))
        return FALSE;

    u8 oldOrder = umodsi3(oldPid, 24);
    u8 newOrder = umodsi3(newPid, 24);
    for (u8 block = 0; block < 4; block++)
        memcpy(substructs[block], copied + 0x20 + 12 * sTre3SubstructOffsets[block][oldOrder], 12);
    for (u8 block = 0; block < 4; block++)
        memcpy(copied + 0x20 + 12 * sTre3SubstructOffsets[block][newOrder], substructs[block], 12);

    Tre3WriteMonWord(copied, newPid);
    Tre3WriteMonWord(copied + 4, newTid);
    checksum = CalculateBoxMonChecksum(copied);
    copied[0x1C] = (u8)checksum;
    copied[0x1D] = (u8)(checksum >> 8);
    EncryptBoxMon(copied);
    memcpy(dest, copied, sizeof(copied));
    return TRUE;
}
#else
bool8 CopyMonData(struct Pokemon *dest, struct Pokemon *src)
{
    if (!dest || !src)
        return FALSE;
#ifdef RUBY_SAPPHIRE
    u8 endAttrNum = 0x4E;
#else
    u8 endAttrNum = 0x50;
#endif
    for (u8 i = 0xA; i <= endAttrNum; i++)
    {
#ifdef RUBY_SAPPHIRE
        if (i == 0x42)
            continue;
#endif
        u32 attr = GetMonData(src, i, 0);
        SetMonData(dest, i, &attr);
    }

    u32 attr = GetMonData(src, ATTR_FONT_LANG, 0);
    SetMonData(dest, ATTR_FONT_LANG, &attr);
    attr = GetMonData(src, ATTR_MARKS, 0);
    SetMonData(dest, ATTR_MARKS, &attr);

    u8 nick[12];
    GetMonData(src, ATTR_NAME, nick);
    SetMonData(dest, ATTR_NAME, nick);
    GetMonData(src, ATTR_OT_NAME, nick);
    SetMonData(dest, ATTR_OT_NAME, nick);
    return TRUE;
}
#endif

void SetMonPidTid(struct Pokemon *mon,u32 pid,u32 tid){
#ifdef TRE_3X
    if (!mon || gDataSizeConfig.monDataSize != 0x64)
        return;
    struct Pokemon *changed = Alloc(gDataSizeConfig.monDataSize);
    if (!changed)
        return;
    memcpy(changed, mon, gDataSizeConfig.monDataSize);
    SetMonData(changed, ATTR_PID, &pid);
    SetMonData(changed, ATTR_TID, &tid);
    if (CopyMonData(changed, mon))
        memcpy(mon, changed, gDataSizeConfig.monDataSize);
    Free(changed);
#elif defined(POKEMON_DATA_NOT_ENCRYPTED)
    // This ROM stores box data directly; its setters also update the checksum.
    SetMonData(mon, ATTR_PID, &pid);
    SetMonData(mon, ATTR_TID, &tid);
#else
    struct Pokemon* changed = Alloc(gDataSizeConfig.monDataSize);
    memcpy(changed, mon, gDataSizeConfig.monDataSize);
    SetMonData(changed, ATTR_PID, &pid);
    SetMonData(changed, ATTR_TID, &tid);

    DecryptBoxMon(changed);

    u32 checksum = GetMonData(changed,ATTR_CHECKSUM,0);

    if(checksum == 0 || checksum == CalculateBoxMonChecksum(changed)){
        EncryptBoxMon(changed);
        memcpy(mon, changed, gDataSizeConfig.monDataSize);
        Free(changed);
        return;
    }

    //如果校验和不正确则重新创建一只精灵
    ZeroMonData(changed);
    CreateMon(changed, GetMonData(mon,ATTR_SPECIES,0), GetMonData(mon, ATTR_LEVEL, 0), 1, 1, pid, 1, tid);
    CopyMonData(changed, mon);

   memcpy(mon, changed, gDataSizeConfig.monDataSize);
   Free(changed);
#endif
}

void ChangePid(u8 nature,u8 gender,u8 shininess){
    u16 species = myTempData->species_2;

    u32 PiD = myTempData->PID;
    u32 TiD = myTempData->TID;

    if(nature > 25){
        nature = CalcNature(PiD);
    }

    if(gender > 1){
        gender = CalcGender(species,PiD);
    } else{
        gender = gender == GENDER_FEMALE ? 0xFE : 0x00;
    }

    if (!shininess){
        do{
            PiD = Random32();
        } while(CheckNotNatureGender(PiD,species,nature,gender));
    }
    else{
        PiD = CreateShinyPid(nature, gender, species, TiD);
    }

    myTempData->PID = PiD;

    struct Pokemon *poke = getCurrentPlayerParty();
    SetMonPidTid(poke,PiD,TiD);
}

u32 CreateShinyPid(u8 nature, u8 gender, u16 species, u32 TiD){
    u16 xored_tid = (TiD & 0xFFFF) ^ (TiD >> 0x10);
    xored_tid = BIC(xored_tid, 7);
    xored_tid |= umodsi3(Random16(), 8);

    u32 PiD;
    do{
        u16 pid1 = 0, pid2 = 0;
        for (u8 i = 0; i < 16; i++){
            u16 bit = 1 << i;
            bool32 set = Random16() & 1;
            if (xored_tid & bit){
                if (set)
                    pid1 |= bit;
                else
                    pid2 |= bit;
            }
            else{
                if (set){
                    pid1 |= bit;
                    pid2 |= bit;
                }
            }
        }
        if (Random16() & 1)
            PiD = (pid1) | (pid2 << 0x10);
        else
            PiD = (pid2) | (pid1 << 0x10);
    } while(CheckNotNatureGender(PiD,species,nature,gender));

    return PiD;
}
