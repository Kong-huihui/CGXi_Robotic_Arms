#include <stdint.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#include <stdio.h>
#include <string.h>
#include "dpdkrf_lib.h"
#include <math.h>

#define UI_MAX_PACK_SIZE 32768

static int correlate(int32_t *s1, int32_t *s2, double *result, int len)
{
    double real = 0;
    double imag = 0;
    int16_t *p16a = (int16_t *)s1;
    int16_t *p16b = (int16_t *)s2;
    for (int i = 0; i < len; i++)
    {
        int rr = p16a[i * 2] * p16b[i * 2] + p16a[i * 2 + 1] * p16b[i * 2 + 1];
        int ii = p16a[i * 2] * p16b[i * 2 + 1] - p16a[i * 2 + 1] * p16b[i * 2];

        real += rr;
        imag += ii;
    }
    *result = real / len / 32768;
    *(result + 1) = imag / len / 32768;
    return 0;
}

#define CALI_ANT_NUM 4
extern int32_t gTxSeq[];
static int searchPeak(int32_t *data, double *result)
{
    double peak[32];
    int maxI = 0;
    double maxV = 0;
    for (int i = 0; i < 16; i++)
    {
        correlate(gTxSeq, data - 2 + i, peak + i * 2, 256);
        double rr = *(peak + i * 2);
        double ii = *(peak + i * 2 + 1);
        double aa = rr * rr + ii * ii;
        if (aa > maxV)
        {
            maxV = aa;
            maxI = i;
        }
    }
    *result = peak[maxI * 2];
    *(result + 1) = peak[maxI * 2 + 1];

    return maxI;
}

int caliLoop(int32_t *ant1, int32_t *ant2, int32_t *ant3, int32_t *ant4, double *coef)
{
    double peakV[CALI_ANT_NUM * 2];
    int peakIdx[CALI_ANT_NUM];
    static int peakIdx_old = 0;
    peakIdx[0] = searchPeak(ant1, &peakV[0]);
    peakIdx[1] = searchPeak(ant2, &peakV[2]);
    peakIdx[2] = searchPeak(ant3, &peakV[4]);
    peakIdx[3] = searchPeak(ant4, &peakV[6]);

    if ((peakIdx[0] != peakIdx[1]) || (peakIdx[1] != peakIdx[2]) || (peakIdx[2] != peakIdx[3]))
    {
        printf("peak pos NOT same, restart!! %d,%d,%d,%d\r\n", peakIdx[0], peakIdx[1], peakIdx[2], peakIdx[3]);
        return 10;
    }
    if (peakIdx_old != peakIdx[0])
    {
        printf("peakIdx_old %d, peakIdx_new %d\n", peakIdx_old, peakIdx[0]);
        peakIdx_old = peakIdx[0];
    }
    double power[CALI_ANT_NUM];
    double maxP = 0;
    double minP = 1e20;
    for (int i = 0; i < CALI_ANT_NUM; i++)
    {
        double t = peakV[i * 2] * peakV[i * 2] + peakV[i * 2 + 1] * peakV[i * 2 + 1];
        power[i] = t;

        if (maxP < t)
            maxP = t;
        if (minP > t)
            minP = t;
    }

    if (minP * 10 < maxP)  // if (minP * 2 < maxP)
    {
        printf("please check cable, power different too much!! %4.1f,%4.1f,%4.1f,%4.1f\r\n", power[0], power[1], power[2], power[3]);
        return 2;
    }

    minP = sqrt(minP);
    maxP = sqrt(maxP);
    if ((minP < 500) || (maxP > 5000)) //if ((minP < 2000) || (maxP > 5000))
    {
        printf("please check gain, power too high or too low!! minP(500)=%4.0f;maxP(5000)=%4.0f; peak = %4.1f,%4.1f,%4.1f,%4.1f\r\n", minP, maxP, peakV[0], peakV[1], peakV[2], peakV[3]);
        return 3;
    }

    for (int i = 0; i < CALI_ANT_NUM; i++)
    {
        coef[i * 2] = peakV[i * 2] * minP / power[i] * 32767;
        coef[i * 2 + 1] = -peakV[i * 2 + 1] * minP / power[i] * 32767;
    }

    return 0;
}
#define CALI_MEAN_TIME 16
static double gCaliCoef[CALI_MEAN_TIME][8];
int caliCheck(int th, double *coef)
{
    double mean[8] = {0, 0, 0, 0, 0, 0, 0, 0};
    for (int i = 0; i < CALI_MEAN_TIME; i++)
    {
        for (int kk = 0; kk < (CALI_ANT_NUM * 2); kk++)
            mean[kk] += gCaliCoef[i][kk] / CALI_MEAN_TIME;
    }

    double var[8] = {0, 0, 0, 0, 0, 0, 0, 0};
    for (int i = 0; i < CALI_MEAN_TIME; i++)
    {
        for (int kk = 0; kk < (CALI_ANT_NUM * 2); kk++)
            var[kk] += (gCaliCoef[i][kk] - mean[kk]) * (gCaliCoef[i][kk] - mean[kk]) / CALI_MEAN_TIME;
    }

    double sumVar = 0;
    for (int kk = 0; kk < (CALI_ANT_NUM * 2); kk++)
    {
        double t = sqrt(var[kk]);
        var[kk] = t;
        sumVar += t;
    }
    sumVar /= (CALI_ANT_NUM * 2);

    printf("cali ok. coef = %4.0f,%4.0f; %4.0f,%4.0f; %4.0f,%4.0f; %4.0f,%4.0f; varAvg=%4.0f\r\n", mean[0], mean[1], mean[2], mean[3], mean[4], mean[5], mean[6], mean[7], sumVar);
    // printf("var = %4.1f,%4.1f; %4.1f,%4.1f; %4.1f,%4.1f; %4.1f,%4.1f;\r\n", var[0], var[1], var[2], var[3], var[4], var[5], var[6], var[7]);

    if (sumVar < th)
    {
        memcpy(coef, mean, sizeof(mean));
        return 0;
    }

    return 1;
}

int caliRx(int tsNum, int32_t *ant1, int32_t *ant2, int32_t *ant3, int32_t *ant4, double *coefOut)
{

        static double coefA[128][8];
        static int idx = -10;
        int flag = 1;

        if (idx >= 0)
            flag = caliLoop(ant1, ant2, ant3, ant4, &coefA[idx % 128][0]);

        idx = idx + 1;
        if (flag != 0)
        {
            if (flag == 10) 
            {
                return 10;
            }

            if (idx > 0)
                idx = 0;
        }
        else
        {
            if (((idx % 128) == 0) && (idx >= 128))
            {
                double mean[8] = {0, 0, 0, 0, 0, 0, 0, 0};
                for (int i = 0; i < 128; i++)
                {
                    for (int kk = 0; kk < (CALI_ANT_NUM * 2); kk++)
                        mean[kk] += coefA[i][kk] / 128;
                }
                static int mIdx = 0;

                memcpy(&gCaliCoef[mIdx % CALI_MEAN_TIME][0], mean, sizeof(mean));
                mIdx++;
                if ((mIdx % CALI_MEAN_TIME) == 0)
                {
                    int ss = caliCheck(300, coefOut); // int ss = caliCheck(100, coefOut);
                    if (ss == 0)
                    {
                        idx = -10;
                        return 1;
                    }
                }
            }
        }

    return 0;
}
