#include "header/funcs.h"

#ifdef ITEM_MODE
extern const u8 CheaterScript[];
extern void main_func(u8 taskId);
extern void (*sItemUseOnFieldCB[])(u8 taskId);
extern void SetUpItemUseOnFieldCallback(u8 taskId);
extern void ScriptContext_SetupScript(const u8 *script);

// 从 fadescreen 指令处运行共用脚本，然后结束场景中的道具使用任务。
#ifdef TRE_3X
static void ItemUseOnField_Cheater(u8 taskId)
{
    ScriptContext_SetupScript(CheaterScript);
    DestroyTask(taskId);
}
#endif

void ItemUseOutOfBattle_Cheater(u8 taskId)
{
#ifdef TRE_3X
    sItemUseOnFieldCB[0] = ItemUseOnField_Cheater;
#else
    // Legacy rebuild ROMs enter through the native field callback. main_func
    // starts the page and releases the item task, as in the source injector.
    sItemUseOnFieldCB[0] = main_func;
#endif
    SetUpItemUseOnFieldCallback(taskId);
}
#endif
