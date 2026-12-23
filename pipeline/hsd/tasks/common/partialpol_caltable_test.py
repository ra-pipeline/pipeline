import pytest

import numpy as np

import pipeline.hsd.tasks.common.partialpol_caltable as partialpol_caltable


@pytest.mark.parametrize(
    'channels, expected_string',
    [
        ([], ""),
        ([0, 1, 2, 3, 4, 5], "0~5"),
        ([4, 2, 1, 0, 5, 3], "0~5"),
        ([1, 2, 3, 5, 6], "1~3;5~6"),
        ([1, 2, 3, 5, 7, 8], "1~3;5;7~8"),
        ([0, 2, 3, 4, 5, 9], "0;2~5;9"),
    ]
)
def test_generate_channelrange(channels: list[str] | np.ndarray, expected_string: str):
    actual_string = partialpol_caltable._generate_channelrange(np.asarray(channels))
    assert actual_string == expected_string
