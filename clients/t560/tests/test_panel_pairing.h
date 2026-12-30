#ifndef T560_TEST_PANEL_PAIRING_H
#define T560_TEST_PANEL_PAIRING_H

/* Registered from the single test binary's main. They write to the user's
 * configuration and cache directories, which main isolates per test. */
void panel_pairing_tests_register(void);

#endif
