// Concurrent chained hash table: 64-bit keys, 16-byte values, one pthread mutex per stripe.
//
// The two synchronization strategies are the same code with a different stripe count:
//   global mutex  = ht_create(buckets, 1, flags)
//   lock striping = ht_create(buckets, 1024, flags)
// Hash, bucket layout, nodes, allocator calls and lock type are therefore identical.
//
// INVARIANTS
//   I1  nlocks and nbuckets are powers of two, and nbuckets >= nlocks. nlocks never changes.
//   I2  A key with hash h lives in bucket h & (nbuckets-1) and is guarded by stripe h & (nlocks-1).
//       Because of I1 every key in a bucket maps to the same stripe, before and after any resize.
//   I3  A key appears at most once in the table.
//   I4  stripes[i].count is the number of nodes in the buckets of stripe i (not kept with
//       HT_SHARED_SIZE, where shared_size holds the total).
//   I5  buckets and nbuckets are read only while holding at least one stripe lock, and written
//       only while holding all of them.
//
// LOCK ORDER AND DEADLOCK
//   An operation on one key holds exactly one stripe lock and acquires no other lock while
//   holding it. The only multi-lock paths (resize, ht_size, ht_check) start with no lock held
//   and acquire stripes in ascending index order. No cycle of waiting threads can form.
//   A resize that is triggered by an insert first releases the insert's lock.
//   Mutexes are not recursive: calling any table function from inside another would deadlock;
//   none does (there are no callbacks).
//
// MEMORY SAFETY
//   A node is reachable only through its bucket chain, and chains are walked only under the
//   stripe lock. ht_find copies the value out, so no pointer to a node escapes. ht_erase can
//   therefore free or reuse a node right after unlinking it. The old bucket array is freed by a
//   resize while it holds every lock. ht_destroy requires that no other thread is using the table.
//
// NODE ALLOCATION
//   By default an erased node goes into a cache private to the erasing thread and the next insert
//   of that thread reuses it, so a steady workload does not call the allocator. The node was
//   unlinked under the lock, so the thread owns it exclusively. A thread that has used a table
//   should call ht_thread_release() before it exits. With HT_MALLOC every new key is malloc'ed
//   inside the critical section and every erased node freed.
#pragma once
#include <stddef.h>
#include <stdint.h>

typedef struct { uint64_t a, b; } Value;

enum {
    HT_NOLOCK = 1,       // no locking at all: only safe when no thread writes (benchmark control)
    HT_PACKED = 2,       // stripes back to back (false sharing) instead of one per 128 B line
    HT_SHARED_SIZE = 4,  // one shared atomic size counter instead of a count per stripe
    HT_COUNT_LOCKS = 8,  // count acquisitions that found the lock held (instrumented runs only)
    HT_FIXED = 16,       // fixed capacity: never resize
    HT_MALLOC = 32,      // allocate and free nodes with malloc instead of the per-thread cache
};

typedef struct HTable HTable;

HTable *ht_create(size_t buckets, unsigned nlocks, unsigned flags);  // rounds up to powers of two
void ht_destroy(HTable *t);
int ht_insert(HTable *t, uint64_t key, Value v);          // 1 inserted, 0 existed (value replaced)
int ht_find(HTable *t, uint64_t key, Value *out);         // 1 found (value copied), 0 absent
int ht_erase(HTable *t, uint64_t key);                    // 1 removed, 0 absent
size_t ht_size(HTable *t);                                // locks every stripe: a consistent count
size_t ht_buckets(HTable *t);
unsigned ht_resizes(HTable *t);
int ht_check(HTable *t);                                  // 0 if I1 to I4 hold
size_t ht_stripe_bytes(const HTable *t);                  // distance between two stripe locks
void ht_thread_reserve(size_t nodes);                     // fill the calling thread's node cache
void ht_thread_release(void);                             // free the calling thread's node cache
// totals for the calling thread when HT_COUNT_LOCKS is set
void ht_lock_counts(uint64_t *acquired, uint64_t *contended);
