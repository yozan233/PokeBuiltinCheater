#include "header/structs.h"

void CpuSet(void *src, void *dest, int control);
//
//#define CPU_SET_SRC_FIXED 0x01000000
//#define CPU_SET_16BIT     0x00000000
//#define CPU_SET_32BIT     0x04000000
//#define CPU_COPY_UNCHECKED(src, dest, size, bit) CpuSet(src, dest, CPU_SET_##bit##BIT | ((size)/(bit/8) & 0x1FFFFF))
//#define CPU_COPY(src, dest, size, bit) CPU_COPY_UNCHECKED(src, dest, size, bit)
//#define CpuCopy16(src, dest, size) CPU_COPY(src, dest, size, 16)

void debug(){

}

void restart(int i){
    asm("bx r0");
}

void LZ77UnCompVram(void *src, void *dest){
	asm("swi 0x12");
}

void CpuSet(void *src, void *dest, int control){
	asm("swi 0xB");
}

void CpuFastSet(const void *src, void *dest, int control){
	asm("swi 0xC");
}

void CpuFastFill(int value, void *dest, int size)                             
{                                                                  
    int tmp = value;                                     
    CpuFastSet(&tmp,dest,0x01000000 | ((size)/(32/8) & 0x1FFFFF));
}

void CopyItemIconPicTo4x4Buffer(void *src, void *dest)
{
    u8 i;

    for (i = 0; i < 3; i++) {
        //CpuCopy16(src + i * 96, dest + i * 128, 0x60);
        CpuSet(src + i * 96, dest + i * 128, 0x00000000 | ((0x60) / (16 / 8) & 0x1FFFFF));
    }
}

#ifdef TRE_3X
/* Native dependencies of the local field-item wrapper. gTasks is an array
 * at the mapped address, not a pointer stored at that address. */
extern struct task gTasks[];
extern void (*sItemUseOnFieldCB[])(u8);
extern void (*gFieldCallback)(void);
void FieldCB_UseItemOnField(void);
void SetUpItemUseCallback(u8 taskId);

enum {
    TRE3_BOX_DATA_OFFSET = 0x20,
    TRE3_BOX_DATA_END = 0x50,
    TRE3_TASK_COUNT = 16,
    TRE3_TASK_REGISTERED_ITEM = 3,
};

static u32 Tre3ReadBoxWord(const u8 *data)
{
    return (u32)data[0] | ((u32)data[1] << 8)
        | ((u32)data[2] << 16) | ((u32)data[3] << 24);
}

static void Tre3XorBoxMon(void *boxMon)
{
    u8 *data = boxMon;
    u32 key = Tre3ReadBoxWord(data) ^ Tre3ReadBoxWord(data + 4);

    /* XOR all twelve words, preserving the header, checksum and party data.
     * Byte accesses also avoid alignment and aliasing assumptions about the
     * project's opaque Pokemon declaration. */
    for (u32 offset = TRE3_BOX_DATA_OFFSET; offset < TRE3_BOX_DATA_END; offset += 4)
    {
        u32 value = Tre3ReadBoxWord(data + offset) ^ key;
        data[offset] = (u8)value;
        data[offset + 1] = (u8)(value >> 8);
        data[offset + 2] = (u8)(value >> 16);
        data[offset + 3] = (u8)(value >> 24);
    }
}

void EncryptBoxMon(void *boxMon)
{
    Tre3XorBoxMon(boxMon);
}

void DecryptBoxMon(void *boxMon)
{
    Tre3XorBoxMon(boxMon);
}

u16 CalculateBoxMonChecksum(void *boxMon)
{
    const u8 *data = boxMon;
    u32 checksum = 0;

    /* The caller supplies the decrypted payload. Substruct order does not
     * change the sum; this helper does not decrypt, rekey or reorder it. */
    for (u32 offset = TRE3_BOX_DATA_OFFSET; offset < TRE3_BOX_DATA_END; offset += 2)
        checksum += (u32)data[offset] | ((u32)data[offset + 1] << 8);
    return (u16)checksum;
}

void SetUpItemUseOnFieldCallback(u8 taskId)
{
    if (taskId >= TRE3_TASK_COUNT)
        return;

    if (gTasks[taskId].priv[TRE3_TASK_REGISTERED_ITEM] != TRUE)
    {
        gFieldCallback = FieldCB_UseItemOnField;
        SetUpItemUseCallback(taskId);
    }
    else
    {
        void (*callback)(u8) = sItemUseOnFieldCB[0];
        if (callback)
            callback(taskId);
    }
}
#endif

#ifdef RUBY_SAPPHIRE
extern u32 gBGTilemapBuffers[];

struct MallocBlock {
	void *malloc;
	u32 size;
};

struct AllocMemory {
    u32 pointer;
    struct MallocBlock blocks[20];
    u8 memory[0x8000];
};

struct AllocMemory *gAllocMemory = (struct AllocMemory*)&gBGTilemapBuffers;

void *Alloc(u32 size){
//	int head = (&gBGTilemapBuffers[21]);
//	int pointer = gBGTilemapBuffers[0];
//
//	struct MallocBlock *block = &gBGTilemapBuffers;

	void *malloc;
	if(gAllocMemory->pointer == 0){
		malloc = &gAllocMemory->memory;
	}
	else{
//		malloc = head + block[pointer].size;
        struct MallocBlock *block = &gAllocMemory->blocks[gAllocMemory->pointer];
        malloc = &(block->malloc) + block->size;
	}
    gAllocMemory->pointer++;

    gAllocMemory->blocks[gAllocMemory->pointer].malloc = malloc;
    gAllocMemory->blocks[gAllocMemory->pointer].size = size;

	return malloc;
}

void *AllocZeroed(u32 size){
	void *malloc = Alloc(size);
	CpuFastFill(0, malloc, size);
	return malloc;
}

void Free(void *malloc){
	if(gAllocMemory->pointer == 0)
		return;
    gAllocMemory->pointer--;
}

void SetGpuReg(u8 reg, u16 value){
	u16 *ptr = (u16 *)(0x04000000 + reg);
    *ptr = value;
}

#endif
