#include "header/funcs.h"

#ifdef ITEM_MODE
extern const u8 CheaterScript[];
extern void (*sItemUseOnFieldCB)(u8 taskId);
extern void SetUpItemUseOnFieldCallback(u8 taskId);
extern void ScriptContext_SetupScript(const u8 *script);

// 从 fadescreen 指令处运行共用脚本，然后结束场景中的道具使用任务。
static void ItemUseOnField_Cheater(u8 taskId)
{
    ScriptContext_SetupScript(CheaterScript);
    DestroyTask(taskId);
}

void ItemUseOutOfBattle_Cheater(u8 taskId)
{
    sItemUseOnFieldCB = ItemUseOnField_Cheater;
    SetUpItemUseOnFieldCallback(taskId);
}
#endif
