#ifndef TRE_3X_RUNTIME_H
#define TRE_3X_RUNTIME_H

/* Included after funcs.h, which supplies the native task/structure types. */
bool8 Tre3StartRuntime(void);
void Tre3ReleaseRuntime(void);
struct MySaveblock *Tre3GetSave(void);
struct MyDatastruct *Tre3GetTempData(void);
u8 **Tre3GetTileBufferSlot(void);
bool8 Tre3PaletteFadeActive(void);

#define mySav (Tre3GetSave())
#define myTempData (Tre3GetTempData())
#define malloc_pointer_loc (Tre3GetTileBufferSlot())

#endif
