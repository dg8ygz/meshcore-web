#pragma once
#include <stdint.h>
struct TestWdt {
  uint32_t CONFIG=0, CRV=0, RREN=0, TASKS_START=0, RR[8]={};
};
extern TestWdt test_wdt;
#define NRF_WDT (&test_wdt)
#define WDT_CONFIG_SLEEP_Run 1
#define WDT_CONFIG_SLEEP_Pos 0
#define WDT_CONFIG_HALT_Pause 0
#define WDT_CONFIG_HALT_Pos 3
#define WDT_RR_RR_Reload 0x6E524635UL
