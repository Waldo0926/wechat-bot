from wxbot.hub import space_unit_codes


def test_space_unit_codes():
    assert space_unit_codes("FIT2004有期末考试吗？") == "FIT2004 有期末考试吗？"
    assert space_unit_codes("fit2004和FIT3155哪个难") == "FIT2004 和 FIT3155 哪个难"
    assert space_unit_codes("FIT 2004 先修") == "FIT2004 先修"
    assert space_unit_codes("怎么申请延期") == "怎么申请延期"
    assert space_unit_codes("电话 12345678") == "电话 12345678"
