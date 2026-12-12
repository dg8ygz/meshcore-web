#include "Telemetry.h"
#include <assert.h>
uint32_t millis(){return 1234;}
int main(){
 uint8_t bytes[3]={0x15,0,42};TelemetryRecord r;
 assert(!telemetry_pop(r));
 for(int i=0;i<100;i++){bytes[2]=i;telemetry_capture(false,123,-100,4,bytes,3);}
 assert(telemetry_depth()==64);assert(telemetry_dropped==36);assert(telemetry_seq==100);
 for(int i=36;i<100;i++){assert(telemetry_pop(r));assert(r.seq==(unsigned)i+1);assert(r.raw[2]==i);assert(r.len==3);assert(r.uptime==1234);}
 assert(!telemetry_pop(r));
 telemetry_capture(false,1,1,1,bytes,256);assert(telemetry_dropped==37);assert(telemetry_depth()==0);
}
