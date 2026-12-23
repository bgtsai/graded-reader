/* 假的 NVML：函式、結構跟 nvml.h 一樣。0＝成功、3＝不支援。第 2 張讀不到耗電。 */
#include <string.h>
typedef struct { unsigned long long total, free, used; } Mem;
static int card[2] = {0, 1};
int nvmlInit_v2(void) { return 0; }
int nvmlSystemGetDriverVersion(char *s, unsigned n) { strncpy(s, "581.57", n); return 0; }
int nvmlDeviceGetCount_v2(unsigned *n) { *n = 2; return 0; }
int nvmlDeviceGetHandleByIndex_v2(unsigned i, void **h) { *h = &card[i]; return 0; }
int nvmlDeviceGetName(void *h, char *s, unsigned n) { strncpy(s, *(int *)h ? "NVIDIA GeForce GTX 1080 Ti" : "NVIDIA GeForce GT 710", n); return 0; }
int nvmlDeviceGetMemoryInfo(void *h, Mem *m) { m->total = 11264ull << 20; m->free = (*(int *)h ? 10280ull : 500ull) << 20; m->used = 827ull << 20; return 0; }
int nvmlDeviceGetTemperature(void *h, int kind, unsigned *v) { if (kind) return 2; *v = 50; return 0; }
int nvmlDeviceGetPowerUsage(void *h, unsigned *v) { if (*(int *)h == 0) return 3; *v = 61499; return 0; }
int nvmlDeviceGetClockInfo(void *h, int kind, unsigned *v) { if (kind != 1) return 2; *v = 1480; return 0; }
