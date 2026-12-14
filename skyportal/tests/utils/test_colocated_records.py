from skyportal.utils.colocated_records import is_richer

SPARSE = {"redshift": None, "n_classifications": 0, "n_photometry": 4, "n_comments": 0}


def test_a_record_holding_what_the_source_lacks_is_richer():
    assert is_richer({**SPARSE, "redshift": 1.1}, SPARSE)
    assert is_richer({**SPARSE, "n_classifications": 2}, SPARSE)
    assert is_richer({**SPARSE, "n_comments": 1}, SPARSE)
    assert is_richer({**SPARSE, "n_photometry": 8}, SPARSE)


def test_a_record_with_no_more_than_the_source_is_not_richer():
    assert not is_richer(SPARSE, SPARSE)
    assert not is_richer({**SPARSE, "n_photometry": 7}, SPARSE)
    full = {"redshift": 0.1, "n_classifications": 1, "n_photometry": 4, "n_comments": 1}
    assert not is_richer({**full, "redshift": 0.2, "n_comments": 3}, full)
    # From an empty light curve, one more point is noise; two is a light curve.
    empty = {**SPARSE, "n_photometry": 0}
    assert not is_richer({**empty, "n_photometry": 1}, empty)
    assert is_richer({**empty, "n_photometry": 2}, empty)
