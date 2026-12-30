#include "test_panel_pairing.h"

#include "app_config.h"
#include "panel_pairing.h"

#include <glib.h>
#include <glib/gstdio.h>

#define PAIRED_ENTITY "sensor.t560_1a2b3c4d_config"
#define RENAMED_ENTITY "sensor.living_room_panel_config"

static void write_config(const gchar *home_assistant_keys)
{
    gchar *directory = app_config_directory_path();
    gchar *path = g_build_filename(directory, "config.ini", NULL);
    gchar *contents = g_strdup_printf(
        "[home_assistant]\nurl=http://192.0.2.1:8123\n"
        "panel_id=t560_1a2b3c4d\n%s",
        home_assistant_keys);

    g_assert_cmpint(g_mkdir_with_parents(directory, 0700), ==, 0);
    g_assert_true(g_file_set_contents(path, contents, -1, NULL));
    g_free(contents);
    g_free(path);
    g_free(directory);
}

static AppConfig *load_config(void)
{
    gchar *failure = NULL;
    AppConfig *config = app_config_load(&failure);

    g_assert_null(failure);
    g_assert_nonnull(config);
    return config;
}

static void assert_cached_entity(const gchar *expected)
{
    gchar *cached = panel_pairing_config_entity();

    g_assert_cmpstr(cached, ==, expected);
    g_free(cached);
}

static void test_usable_entities(void)
{
    g_assert_true(panel_pairing_config_entity_is_usable(PAIRED_ENTITY));
    g_assert_true(panel_pairing_config_entity_is_usable(RENAMED_ENTITY));

    g_assert_false(panel_pairing_config_entity_is_usable(NULL));
    g_assert_false(panel_pairing_config_entity_is_usable(""));
    g_assert_false(panel_pairing_config_entity_is_usable("sensor."));
    g_assert_false(panel_pairing_config_entity_is_usable("light.lamp"));
    g_assert_false(panel_pairing_config_entity_is_usable("sensor.A_config"));
    g_assert_false(panel_pairing_config_entity_is_usable("sensor.a.b"));
    g_assert_false(panel_pairing_config_entity_is_usable("sensor.a/../b"));
    g_assert_false(panel_pairing_config_entity_is_usable("sensor.a b"));
}

static void test_entity_length_limit(void)
{
    gchar *object_id = g_strnfill(248, 'a');
    gchar *longest = g_strconcat("sensor.", object_id, NULL);
    gchar *too_long = g_strconcat(longest, "a", NULL);

    g_assert_true(panel_pairing_config_entity_is_usable(longest));
    g_assert_false(panel_pairing_config_entity_is_usable(too_long));

    g_free(too_long);
    g_free(longest);
    g_free(object_id);
}

/* The case this exists for: the device was given a name right after it was
 * added, and the ID stored at pairing now belongs to nothing. */
static void test_a_renamed_sensor_is_followed(void)
{
    write_config("");
    g_assert_true(panel_pairing_store_config_entity(PAIRED_ENTITY));
    AppConfig *config = load_config();
    g_assert_cmpstr(config->config_entity, ==, PAIRED_ENTITY);
    g_assert_false(config->config_entity_pinned);

    g_assert_true(app_config_adopt_config_entity(config, RENAMED_ENTITY));
    g_assert_cmpstr(config->config_entity, ==, RENAMED_ENTITY);
    assert_cached_entity(RENAMED_ENTITY);
    app_config_free(config);

    /* And the next start asks for the right one straight away. */
    config = load_config();
    g_assert_cmpstr(config->config_entity, ==, RENAMED_ENTITY);
    app_config_free(config);
}

static void test_an_unchanged_entity_writes_nothing(void)
{
    write_config("");
    g_assert_true(panel_pairing_store_config_entity(PAIRED_ENTITY));
    AppConfig *config = load_config();

    /* Removed, so that a write would be seen as the file coming back. */
    gchar *path = app_config_cache_path("config-entity");
    g_assert_cmpint(g_unlink(path), ==, 0);
    g_free(path);

    g_assert_false(app_config_adopt_config_entity(config, PAIRED_ENTITY));
    g_assert_cmpstr(config->config_entity, ==, PAIRED_ENTITY);
    assert_cached_entity(NULL);
    app_config_free(config);
}

static void test_a_missing_or_unusable_entity_changes_nothing(void)
{
    write_config("");
    g_assert_true(panel_pairing_store_config_entity(PAIRED_ENTITY));
    AppConfig *config = load_config();

    g_assert_false(app_config_adopt_config_entity(config, NULL));
    g_assert_false(app_config_adopt_config_entity(config, ""));
    g_assert_false(app_config_adopt_config_entity(config, "sensor.a/b"));
    g_assert_cmpstr(config->config_entity, ==, PAIRED_ENTITY);
    assert_cached_entity(PAIRED_ENTITY);
    app_config_free(config);
}

static void test_an_entity_from_the_file_wins(void)
{
    write_config("config_entity=sensor.chosen_by_hand\n");
    g_assert_true(panel_pairing_store_config_entity(PAIRED_ENTITY));
    AppConfig *config = load_config();
    g_assert_cmpstr(config->config_entity, ==, "sensor.chosen_by_hand");
    g_assert_true(config->config_entity_pinned);

    g_assert_false(app_config_adopt_config_entity(config, RENAMED_ENTITY));
    g_assert_cmpstr(config->config_entity, ==, "sensor.chosen_by_hand");
    assert_cached_entity(PAIRED_ENTITY);
    app_config_free(config);
}

void panel_pairing_tests_register(void)
{
    g_test_add_func("/pairing/usable-entities", test_usable_entities);
    g_test_add_func("/pairing/entity-length", test_entity_length_limit);
    g_test_add_func("/pairing/renamed-sensor",
                    test_a_renamed_sensor_is_followed);
    g_test_add_func("/pairing/unchanged-entity",
                    test_an_unchanged_entity_writes_nothing);
    g_test_add_func("/pairing/unusable-entity",
                    test_a_missing_or_unusable_entity_changes_nothing);
    g_test_add_func("/pairing/entity-from-the-file",
                    test_an_entity_from_the_file_wins);
}
