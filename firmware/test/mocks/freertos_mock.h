#pragma once
typedef void* SemaphoreHandle_t;
#define portMAX_DELAY 0xFFFFFFFFu
#define pdMS_TO_TICKS(x) (x)
inline SemaphoreHandle_t xSemaphoreCreateMutex() { return (void*)1; }
inline int xSemaphoreTake(SemaphoreHandle_t, unsigned) { return 1; }
inline int xSemaphoreGive(SemaphoreHandle_t) { return 1; }
inline int xTaskCreate(void (*)(void*), const char*, unsigned, void*, int, void*) { return 1; }
inline void vTaskDelay(unsigned) {}
