"""Hardware-independent Trackside tests."""


def confirm_map(console, track=None):
    """Begin a driving test after the shared map check."""
    from .test_mapping import make_map
    console.mapper.track = track or make_map()
    console.review_track()
    console.accept_track()
    assert console.track_step is None
