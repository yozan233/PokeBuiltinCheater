.thumb @make the assembler assemble it in thumb
.global Chuan @make it a global function
.thumb_func @make the assembler know that the function is in thumb

@; Each layout must match the native instructions overwritten by its hook.
	Chuan:
	.ifdef TRE_3X
@; Hook at entry+0x10 replaces BL collision, CMP and BNE (eight bytes).
@; Native r4 is the direction, r5 is the caller's u16 value, not RAM pointers.
	ldr r3, =throughWallFlag
	ldrb r3, [r3]
	cmp r3, #0
	beq check_collision_tre3
	mov r0, #0
	b collision_done_tre3

check_collision_tre3:
	ldr r3, =CheckForPlayerAvatarCollision
	bl branch_r3_tre3

collision_done_tre3:
	cmp r0, #0
	bne collision_blocked_tre3
	ldr r3, =PlayerNotOnBikeMoving
	add r3, #0x18
	bx r3

collision_blocked_tre3:
	ldr r3, =PlayerNotOnBikeMoving
	add r3, #0x76
	bx r3

branch_r3_tre3:
	bx r3
	.else
	.ifdef TRE_210
	ldr r1, =throughWallFlag
	ldrb r1, [r1]
	cmp r1, #0
	beq check_collision
	mov r0, #0
	b collision_done

check_collision:
	ldr r3, =CheckForPlayerAvatarCollision
	bl branch_r3

collision_done:
	lsl r0, r0, #0x18
	lsr r4, r0, #0x18
	ldr r3, =PlayerNotOnBikeMoving
	add r3, #0x14

branch_r3:
	bx r3
	.else
	ldr r1, =throughWallFlag
	ldrb r1, [r1]
	cmp r1, #0
	bne skip_collision
	ldr r3, =CheckForPlayerAvatarCollision
	bl branch_r3_chuan_shuo
	b collision_done_chuan_shuo

skip_collision:
	mov r0, #0

collision_done_chuan_shuo:
	mov r3, r0
	strb r3, [r4]
	mov r3, r7
	add r3, r5
	ldr r2, =PlayerNotOnBikeMoving
	add r2, #0x26
	bx r2

branch_r3_chuan_shuo:
	bx r3
	.endif
	.endif


