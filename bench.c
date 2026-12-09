// Fixed 128 x 128 x 32 grid. Sample a rounded solid with three intersecting
// bores.
#include <math.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <unistd.h>
static double now(void) {
  struct timespec t;
  clock_gettime(CLOCK_MONOTONIC, &t);
  return t.tv_sec + t.tv_nsec * 1e-9;
}
static unsigned grid(double shift) {
  unsigned hits = 0;
  for (int k = 0; k < 32; k++)
    for (int j = 0; j < 128; j++)
      for (int i = 0; i < 128; i++) {
        double x = (i - 63.5) / 64., y = (j - 63.5) / 64.,
               z = (k - 15.5) / 16. + shift;
        double a = fabs(x) - .54, b = fabs(y) - .54, c = fabs(z) - .54;
        a = a > 0 ? a : 0;
        b = b > 0 ? b : 0;
        c = c > 0 ? c : 0;
        hits += (sqrt(a * a + b * b + c * c) < .32 && x * x + y * y > .091 &&
                 y * y + z * z > .091 && x * x + z * z > .091);
      }
  return hits;
}
typedef struct {
  double end;
  long blocks;
  unsigned sum;
} Job;
static void *run(void *arg) {
  Job *j = arg;
  do {
    j->sum += grid((j->blocks % 97) * .00031);
    j->blocks++;
  } while (now() < j->end);
  return NULL;
}
static double measure(int n) {
  if (n < 1 || n > 128)
    return -1;
  pthread_t threads[128];
  Job jobs[128] = {0};
  double start = now();
  int m = 0;
  for (; m < n; m++) {
    jobs[m].end = start + 1.;
    if (pthread_create(&threads[m], NULL, run, &jobs[m]))
      break;
  }
  long blocks = 0;
  unsigned sum = 0;
  for (int i = 0; i < m; i++) {
    pthread_join(threads[i], NULL);
    blocks += jobs[i].blocks;
    sum += jobs[i].sum;
  }
  double elapsed = now() - start;
  return m == n && sum ? blocks * .524288 / elapsed : -1;
}
#ifdef NODE
#include <jni.h>
JNIEXPORT jdouble JNICALL Java_org_pallas_cluster_Node_measure(JNIEnv *e,
                                                               jclass c,
                                                               jint n) {
  return measure(n);
}
JNIEXPORT jint JNICALL Java_org_pallas_cluster_Node_check(JNIEnv *e, jclass c) {
  return grid(0);
}
#else
int main(int argc, char **argv) {
  if (argc != 2)
    return 2;
  printf("%u %.6f\n", grid(0), measure(atoi(argv[1])));
}
#endif
