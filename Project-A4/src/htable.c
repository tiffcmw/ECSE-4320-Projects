#include "htable.h"
#include "common.h"
#include <stdatomic.h>

#define MAX_LOAD 2  // resize when a stripe's share of keys exceeds this many per bucket

typedef struct Node {
    struct Node *next;
    uint64_t key;
    Value val;
} Node;

typedef struct {
    pthread_mutex_t m;
    size_t count;  // guarded by m
} Stripe;

struct HTable {
    // read-mostly fields, on their own line
    _Alignas(LINE) Node **buckets;  // I5
    size_t nbuckets;                // I5
    char *stripes;
    size_t stride, nlocks;
    unsigned flags, resizes;        // resizes is written under all locks
    // written by every insert and erase when HT_SHARED_SIZE is set
    _Alignas(LINE) atomic_size_t shared_size;
#ifdef BUG_SIZE_RACE
    _Alignas(LINE) volatile size_t naive_size;
#endif
};

#define CACHE_MAX 8192  // nodes a thread keeps before it gives erased nodes back to the allocator

static _Thread_local Node *tl_free;
static _Thread_local size_t tl_nfree;

static Node *node_get(const HTable *t) {
    Node *n = tl_free;
    if (n && !(t->flags & HT_MALLOC)) {
        tl_free = n->next;
        tl_nfree--;
        return n;
    }
    n = malloc(sizeof *n);
    if (!n) { fprintf(stderr, "out of memory\n"); exit(2); }
    return n;
}
static void node_put(const HTable *t, Node *n) {  // n is unlinked and owned by this thread
    if ((t->flags & HT_MALLOC) || tl_nfree >= CACHE_MAX) {
        free(n);
        return;
    }
    n->next = tl_free;
    tl_free = n;
    tl_nfree++;
}
void ht_thread_reserve(size_t nodes) {
    while (tl_nfree < nodes) {
        Node *n = malloc(sizeof *n);
        if (!n) { fprintf(stderr, "out of memory\n"); exit(2); }
        n->next = tl_free;
        tl_free = n;
        tl_nfree++;
    }
}
void ht_thread_release(void) {
    for (Node *n = tl_free, *next; n; n = next) { next = n->next; free(n); }
    tl_free = NULL;
    tl_nfree = 0;
}

static _Thread_local uint64_t tl_acquired, tl_contended;
void ht_lock_counts(uint64_t *acquired, uint64_t *contended) { *acquired = tl_acquired; *contended = tl_contended; }

static inline Stripe *stripe_at(const HTable *t, size_t i) { return (Stripe *)(t->stripes + i * t->stride); }

static inline void lock_stripe(HTable *t, Stripe *s) {
    if (t->flags & HT_NOLOCK) return;
    if (t->flags & HT_COUNT_LOCKS) {
        tl_acquired++;
        if (pthread_mutex_trylock(&s->m) == 0) return;
        tl_contended++;
    }
    pthread_mutex_lock(&s->m);
}
static inline void unlock_stripe(HTable *t, Stripe *s) {
    if (!(t->flags & HT_NOLOCK)) pthread_mutex_unlock(&s->m);
}
static void lock_all(HTable *t) {  // ascending order, see LOCK ORDER
    for (size_t i = 0; i < t->nlocks; i++) pthread_mutex_lock(&stripe_at(t, i)->m);
}
static void unlock_all(HTable *t) {
    for (size_t i = 0; i < t->nlocks; i++) pthread_mutex_unlock(&stripe_at(t, i)->m);
}

static size_t round_pow2(size_t x) {
    size_t p = 1;
    while (p < x) p *= 2;
    return p;
}

HTable *ht_create(size_t buckets, unsigned nlocks, unsigned flags) {
    HTable *t = xzalloc(sizeof *t);
    t->nlocks = round_pow2(nlocks ? nlocks : 1);
    t->nbuckets = round_pow2(buckets > t->nlocks ? buckets : t->nlocks);
    t->flags = flags;
    t->stride = flags & HT_PACKED ? sizeof(Stripe) : LINE;
    _Static_assert(sizeof(Stripe) <= LINE, "a stripe must fit in one line");
    t->buckets = xzalloc(t->nbuckets * sizeof *t->buckets);
    t->stripes = xzalloc(t->nlocks * t->stride);
    for (size_t i = 0; i < t->nlocks; i++)
        if (pthread_mutex_init(&stripe_at(t, i)->m, NULL) != 0) { fprintf(stderr, "mutex init failed\n"); exit(2); }
    return t;
}

void ht_destroy(HTable *t) {
    for (size_t b = 0; b < t->nbuckets; b++)
        for (Node *n = t->buckets[b], *next; n; n = next) { next = n->next; free(n); }
    for (size_t i = 0; i < t->nlocks; i++) pthread_mutex_destroy(&stripe_at(t, i)->m);
    free(t->buckets);
    free(t->stripes);
    free(t);
}

// Doubles the bucket array if no other thread has done so since `seen` was read.
static void resize(HTable *t, size_t seen) {
    lock_all(t);
    if (t->nbuckets == seen) {
        size_t nb = seen * 2;
        Node **fresh = calloc(nb, sizeof *fresh);
        if (fresh) {  // on allocation failure keep the old array: slower, still correct
            for (size_t b = 0; b < seen; b++)
                for (Node *n = t->buckets[b], *next; n; n = next) {
                    next = n->next;
                    size_t d = mix64(n->key) & (nb - 1);
                    n->next = fresh[d];
                    fresh[d] = n;
                }
            free(t->buckets);
            t->buckets = fresh;
            t->nbuckets = nb;
            t->resizes++;
        }
    }
    unlock_all(t);
}

int ht_insert(HTable *t, uint64_t key, Value v) {
    uint64_t h = mix64(key);
    Stripe *s = stripe_at(t, h & (t->nlocks - 1));
#ifdef BUG_STALE_BUCKET
    Node **stale = &t->buckets[h & (t->nbuckets - 1)];  // WRONG: chosen before the lock is held
#endif
    lock_stripe(t, s);
#ifdef BUG_STALE_BUCKET
    Node **head = stale;
#else
    Node **head = &t->buckets[h & (t->nbuckets - 1)];
#endif
    for (Node *n = *head; n; n = n->next)
        if (n->key == key) {
            n->val = v;
            unlock_stripe(t, s);
            return 0;
        }
    Node *n = node_get(t);  // inside the critical section: only needed for a new key
    n->key = key;
    n->val = v;
    n->next = *head;
    *head = n;
    size_t load;  // estimate of the keys in the whole table
    if (t->flags & HT_SHARED_SIZE)
        load = atomic_fetch_add_explicit(&t->shared_size, 1, memory_order_relaxed) + 1;
    else
        load = ++s->count * t->nlocks;
    size_t seen = t->nbuckets;
    unlock_stripe(t, s);
#ifdef BUG_SIZE_RACE
    t->naive_size++;  // WRONG: unprotected read-modify-write
#endif
    if (load > seen * MAX_LOAD && !(t->flags & (HT_NOLOCK | HT_FIXED))) resize(t, seen);
    return 1;
}

int ht_find(HTable *t, uint64_t key, Value *out) {
    uint64_t h = mix64(key);
    Stripe *s = stripe_at(t, h & (t->nlocks - 1));
    lock_stripe(t, s);
    for (Node *n = t->buckets[h & (t->nbuckets - 1)]; n; n = n->next)
        if (n->key == key) {
            *out = n->val;
            unlock_stripe(t, s);
            return 1;
        }
    unlock_stripe(t, s);
    return 0;
}

int ht_erase(HTable *t, uint64_t key) {
    uint64_t h = mix64(key);
    Stripe *s = stripe_at(t, h & (t->nlocks - 1));
    lock_stripe(t, s);
    for (Node **link = &t->buckets[h & (t->nbuckets - 1)]; *link; link = &(*link)->next)
        if ((*link)->key == key) {
            Node *n = *link;
            *link = n->next;
            if (t->flags & HT_SHARED_SIZE) atomic_fetch_sub_explicit(&t->shared_size, 1, memory_order_relaxed);
            else s->count--;
            unlock_stripe(t, s);
#ifdef BUG_SIZE_RACE
            t->naive_size--;  // WRONG: unprotected read-modify-write
#endif
            node_put(t, n);  // unlinked, and no reader can hold a pointer to it
            return 1;
        }
    unlock_stripe(t, s);
    return 0;
}

size_t ht_size(HTable *t) {
#ifdef BUG_SIZE_RACE
    return t->naive_size;
#endif
    if (t->flags & HT_SHARED_SIZE) return atomic_load(&t->shared_size);
    size_t n = 0;
    lock_all(t);
    for (size_t i = 0; i < t->nlocks; i++) n += stripe_at(t, i)->count;
    unlock_all(t);
    return n;
}

size_t ht_buckets(HTable *t) {
    pthread_mutex_lock(&stripe_at(t, 0)->m);
    size_t n = t->nbuckets;
    pthread_mutex_unlock(&stripe_at(t, 0)->m);
    return n;
}
unsigned ht_resizes(HTable *t) {
    pthread_mutex_lock(&stripe_at(t, 0)->m);
    unsigned n = t->resizes;
    pthread_mutex_unlock(&stripe_at(t, 0)->m);
    return n;
}
size_t ht_stripe_bytes(const HTable *t) { return t->stride; }

int ht_check(HTable *t) {
    int bad = 0;
    lock_all(t);
    size_t total = 0;
    size_t *per = xzalloc(t->nlocks * sizeof *per);
    if (t->nbuckets < t->nlocks || (t->nbuckets & (t->nbuckets - 1))) bad |= 1;
    for (size_t b = 0; b < t->nbuckets; b++)
        for (Node *n = t->buckets[b]; n; n = n->next) {
            if ((mix64(n->key) & (t->nbuckets - 1)) != b) bad |= 2;  // I2
            for (Node *m = n->next; m; m = m->next)
                if (m->key == n->key) bad |= 4;  // I3
            per[b & (t->nlocks - 1)]++;
            total++;
        }
    if (t->flags & HT_SHARED_SIZE) {
        if (atomic_load(&t->shared_size) != total) bad |= 8;
    } else {
        for (size_t i = 0; i < t->nlocks; i++)
            if (stripe_at(t, i)->count != per[i]) bad |= 8;  // I4
    }
    unlock_all(t);
    free(per);
    return bad;
}
