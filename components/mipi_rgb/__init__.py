"""A fork of the `mipi_rgb` display component of ESPHome 2026.8.0.

It adds what `components/st7701s` adds to its own upstream, with the same
names and the same meaning: `bounce_buffer_lines`, `force_restart` and
`take_stats()`. The reasoning is written out there, in `st7701s.h`, and only
summarised here.

The model list is cut down to the one board of this repository that uses it.
Everything else is upstream's, and is kept that way so that the two can be
compared when ESPHome moves on.
"""

CODEOWNERS = ["@clydebarrow"]
DOMAIN = "mipi_rgb"
