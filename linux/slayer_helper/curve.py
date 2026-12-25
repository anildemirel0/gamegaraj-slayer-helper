"""Fan eğrisi: 8 adet [sıcaklık C, hız %] noktası."""

POINTS = 8
TEMP_MIN, TEMP_MAX = 30, 100
CRITICAL_TEMP = 95  # bu sıcaklıktan sonra eğri ne derse desin fan %100

# Dengeli eğri, EC'de kayıtlı OEM tablosunun 8 noktaya örneklenmiş hali.
DEFAULT_CURVES = {
    "silent": [[50, 0], [58, 20], [64, 30], [70, 40], [75, 50], [80, 60], [86, 75], [92, 90]],
    "balanced": [[48, 0], [53, 31], [58, 38], [64, 50], [69, 56], [74, 66], [79, 79], [85, 90]],
    "turbo": [[45, 30], [50, 40], [56, 50], [62, 60], [68, 70], [74, 80], [80, 92], [85, 100]],
}


def validate(points):
    """Eğriyi doğrular ve int listesi olarak döndürür; hatalıysa ValueError."""
    if not isinstance(points, list) or len(points) != POINTS:
        raise ValueError(f"Eğri {POINTS} noktadan oluşmalı")
    result = []
    for point in points:
        if not isinstance(point, (list, tuple)) or len(point) != 2:
            raise ValueError("Nokta [sıcaklık, hız] olmalı")
        temp, duty = point
        if type(temp) is not int or type(duty) is not int:
            raise ValueError("Eğri değerleri tam sayı olmalı")
        if not TEMP_MIN <= temp <= TEMP_MAX or not 0 <= duty <= 100:
            raise ValueError("Eğri değeri aralık dışında")
        if result and (temp <= result[-1][0] or duty < result[-1][1]):
            raise ValueError("Sıcaklık artmalı, hız azalmamalı")
        result.append([temp, duty])
    return result


def interpolate(points, temp):
    if temp <= points[0][0]:
        return points[0][1]
    for (t0, d0), (t1, d1) in zip(points, points[1:]):
        if temp <= t1:
            return round(d0 + (temp - t0) * (d1 - d0) / (t1 - t0))
    return points[-1][1]


class CurveRunner:
    """Histerezisli eğri değerlendirme: küçük sıcaklık oynamalarında fan sabit kalır."""

    def __init__(self, points, up=3, down=3):
        self.points = points
        self.up = up
        self.down = down
        self._held = None

    def duty(self, temp):
        if temp >= CRITICAL_TEMP:
            self._held = temp
            return 100
        if (self._held is None or temp - self._held >= self.up
                or self._held - temp >= self.down):
            self._held = temp
        return interpolate(self.points, self._held)
