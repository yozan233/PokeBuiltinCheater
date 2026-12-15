#include "header/funcs.h"

#ifdef TRE_3X
#include "header/get_attr.h"
#include "header/tre_3x_mon_fields.h"

/* This file deliberately calls the native symbols, without data.h aliases. */
void *Tre3Alloc(u32 size)
{
    return Alloc(size, 0);
}

void *Tre3AllocZeroed(u32 size)
{
    return AllocZeroed(size, 0);
}

u16 Tre3Random(void)
{
    return (u16)(Random() >> 16);
}

u32 Tre3GetMonData(struct Pokemon *mon, u8 request, const void *data)
{
    u32 field = Tre3MonField(request);
    if (field > 0xFF)
    {
        if (data && (request == ATTR_NAME || request == ATTR_OT_NAME))
            *(u8 *)data = 0xFF;
        return 0;
    }
    if (request == ATTR_NAME)
    {
        /* TRE can return 12 bytes plus EOS; legacy callers have 11/12 bytes. */
        u8 nativeName[13];
        if (!data)
            return 0;
        for (u8 i = 0; i < sizeof(nativeName); i++)
            nativeName[i] = 0xFF;
        GetMonData(mon, (u8)field, nativeName);
        u8 length = 0;
        while (length < 10 && nativeName[length] != 0xFF)
        {
            ((u8 *)data)[length] = nativeName[length];
            length++;
        }
        ((u8 *)data)[length] = 0xFF;
        return length;
    }
    return GetMonData(mon, (u8)field, data);
}

void Tre3SetMonData(struct Pokemon *mon, u8 request, const void *data)
{
    u32 field = Tre3MonField(request);
    if (field > 0xFF || !data)
        return;
    if (request == ATTR_NAME)
    {
        /* MonRenameBySpecies supplies only 11 bytes. Never let the native
         * extended-name setter read data[11] from that caller buffer.
         * The current UI edits ten bytes; explicitly clear the extra two. */
        u8 nativeName[13];
        const u8 *name = data;
        for (u8 i = 0; i < sizeof(nativeName); i++)
            nativeName[i] = 0xFF;
        for (u8 i = 0; i < 10 && name[i] != 0xFF; i++)
            nativeName[i] = name[i];
        SetMonData(mon, (u8)field, nativeName);
        return;
    }
    SetMonData(mon, (u8)field, data);
}
#endif

#ifdef TRE_3X
#include "header/tre_3x_runtime.h"

extern void task_loader(u8);
extern void task_02(u8);

struct Tre3Runtime
{
    struct MySaveblock save;
    struct MyDatastruct temp;
};

/* No writable globals: this project's data/bss are linked into the ROM.
 * The cheat task owns the heap pointer in otherwise unused data[12..15]. */
static struct Tre3Runtime *Tre3FindRuntime(void)
{
    for (u8 i = 0; i < 16; i++)
    {
        struct task *task = &gTasks[i];
        if (task->inuse
            && (task->fptr == task_loader || task->fptr == task_02)
            && task->priv[12] == 0x5452 && task->priv[13] == 0xABAD)
            return (struct Tre3Runtime *)((u32)task->priv[14]
                                          | ((u32)task->priv[15] << 16));
    }
    return NULL;
}

bool8 Tre3StartRuntime(void)
{
    if (Tre3FindRuntime())
        return TRUE;
    struct Tre3Runtime *runtime = Tre3AllocZeroed(sizeof(*runtime));
    if (!runtime)
        return FALSE;
    runtime->save.malloc = Tre3AllocZeroed(0x1004);
    if (!runtime->save.malloc)
    {
        Free(runtime);
        return FALSE;
    }
    u8 taskId = CreateTask(task_loader, 1);
    /* TRE's native CreateTask returns 0 (not 0xFF) when all slots are busy. */
    if (taskId >= 16 || !gTasks[taskId].inuse || gTasks[taskId].fptr != task_loader)
    {
        Free(runtime->save.malloc);
        Free(runtime);
        return FALSE;
    }
    runtime->save.task_id = taskId;
    gTasks[taskId].priv[12] = 0x5452;
    gTasks[taskId].priv[13] = 0xABAD;
    gTasks[taskId].priv[14] = (u32)runtime & 0xFFFF;
    gTasks[taskId].priv[15] = (u32)runtime >> 16;
    return TRUE;
}

void Tre3ReleaseRuntime(void)
{
    struct Tre3Runtime *runtime = Tre3FindRuntime();
    if (!runtime)
        return;
    u8 taskId = runtime->save.task_id;
    gTasks[taskId].priv[12] = 0;
    gTasks[taskId].priv[13] = 0;
    DestroyTask(taskId);
    Free(runtime->save.malloc);
    Free(runtime);
}

struct MySaveblock *Tre3GetSave(void)
{
    struct Tre3Runtime *runtime = Tre3FindRuntime();
    return runtime ? &runtime->save : NULL;
}

struct MyDatastruct *Tre3GetTempData(void)
{
    struct Tre3Runtime *runtime = Tre3FindRuntime();
    return runtime ? &runtime->temp : NULL;
}

u8 **Tre3GetTileBufferSlot(void)
{
    struct Tre3Runtime *runtime = Tre3FindRuntime();
    return runtime ? &runtime->save.malloc : NULL;
}

bool8 Tre3PaletteFadeActive(void)
{
    /* All three native BeginNormalPaletteFade bodies set bit 31 at +0x0C. */
    return (((volatile u8 *)gPaletteFade)[0x0F] & 0x80) != 0;
}
#else
extern u8 **malloc_pointer_loc;
extern struct MySaveblock *mySav;
#endif
extern struct rbox_short rbox_table[];
extern struct WindowTemplate gButtonWindowTemplate[];
extern const u8 sTrainerCardTextColors[];

struct superstate *super = (struct superstate *)&gMain;
#ifndef TRE_3X
struct MyDatastruct *myTempData = (struct MyDatastruct *)&gStringVar1;
#endif
struct task *tasks = (struct task *)&gTasks;
struct fade_ctrl *pal_fade_control = (struct fade_ctrl *)&gPaletteFade;

#ifndef TRE_3X
struct MySaveblock *mySav = (struct MySaveblock *)&gSpecialVar_0x8004;
u8 **malloc_pointer_loc = (u8 **)&gSpecialVar_0x8004;
#endif

#ifndef RUBY_SAPPHIRE
void ShowBg01(){
    ShowBg(0);
    ShowBg(1);
}

void ChangeBgXY(u8 bg_id){
    ChangeBgX(bg_id,0,0);
    ChangeBgY(bg_id,0,0);
}

void SetBg1TilemapBuffer(){
    SetBgTilemapBuffer(1,*malloc_pointer_loc+4);
}

void CopyDiplomaTilemapBuffer(){
    CopyToBgTilemapBuffer(1,sDiplomaTilemap,0,0);
}

void CopyBgTilemapBufferToVram01(){
    CopyBgTilemapBufferToVram(0);
    CopyBgTilemapBufferToVram(1);
}

void InitMainWindows(){
    InitWindows(rbox_table);
    DeactivateAllTextPrinters();
}

u8 InitSecondWindows(){
    return AddWindow(gButtonWindowTemplate);
}

void FillMainWindowPixelRect(u16 x, u16 y, u16 width, u16 height){
    FillWindowPixelRect(0,0,x,y,width,height);
}

void UpdateMainWindowsText(u8 font,u8 *str,u8 x,u8 y){
    AddTextPrinterParameterized3(0,font,x,y,sTrainerCardTextColors,0,str);
}

void UpdateSecondWindowsText(u8 *str,u8 x,u8 y){
    AddTextPrinterParameterized(mySav->boxId,1,str,x,y,0,0); //按键提示
}
#endif

void ResetAllSpriteData(){
    ResetSpriteData();
    ResetPaletteFade();
    FreeAllSpritePalettes();
}

u16 *GetBGPaletteMem(int offset){
    return &gPlttBufferUnfaded[offset];
}

u16 *GetOBJPaletteMem(int offset){
    return GetBGPaletteMem(0x100+offset);
}

u16 *GetBGPaletteMem2(int offset){
    return &gPlttBufferFaded[offset];
}

u16 *GetOBJPaletteMem2(int offset){
    return GetBGPaletteMem2(0x100+offset);
}


