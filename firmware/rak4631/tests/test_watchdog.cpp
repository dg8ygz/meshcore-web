#include "StreamWatchdog.h"
#include <assert.h>
TestWdt test_wdt;
int main() {
  StreamWatchdog w;
  w.acknowledged(1000); // No connection, no activation, no feeding.
  assert(!w.armed() && test_wdt.TASKS_START==0 && test_wdt.RR[0]==0);
  w.connected(10000);
  assert(w.armed() && test_wdt.TASKS_START==1 && test_wdt.RREN==1);
  assert(test_wdt.CRV+1==300UL*32768 && (test_wdt.CONFIG&1));
  assert(w.idle_ms(309999)==299999 && w.idle_ms(310001)==300001);
  w.connected(310002); // Reconnect must not mask missing SEND_OK.
  assert(w.idle_ms(310003)==300003 && test_wdt.RR[0]==0);
  w.acknowledged(310004);
  assert(test_wdt.RR[0]==0x6E524635 && w.idle_ms(310005)==1);
  test_wdt.RR[0]=0;w.connected(310006);
  assert(test_wdt.RR[0]==0 && w.idle_ms(310006)==2);
  w.acknowledged(0xfffffff0);
  assert(w.idle_ms(0x20)==48); // millis rollover.
}
