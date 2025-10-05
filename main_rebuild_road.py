import requests
from geopy.distance import distance


def is_point_near_route_simple(bad_point, route_geometry, max_distance=20):
    bad_coords = (bad_point['lat'], bad_point['lon'])
    for segment in route_geometry:
        coords_str = segment['selection'].replace('LINESTRING(', '').replace(')', '')
        points = coords_str.split(',')
        for point_str in points:
            lon_str, lat_str = point_str.strip().split(' ')
            route_coords = (float(lat_str), float(lon_str))
            if distance(bad_coords, route_coords).meters <= max_distance:
                return True
    return False


def get_road(p_A, p_B, list_exect, severity="soft"):
    url = "https://routing.api.2gis.com/routing/7.0.0/global?key=783e0858-39de-4c83-a72c-bc2858c795be"
    headers = {'Content-Type': 'application/json', 'X-App-Id': "ru.gishackathon.app05"}
    data = {
        "points": [
            {"type": "stop", "lon": p_A[0], "lat": p_A[1]},
            {"type": "stop", "lon": p_B[0], "lat": p_B[1]}
        ],
        "locale": "ru",
        "transport": "walking",
        "route_mode": "fastest",
        "traffic_mode": "statistics"
    }

    if list_exect:
        data["exclude"] = []
        for point in list_exect:
            data["exclude"].append({
                "type": "point",
                "severity": severity,
                "extent": 20,
                "points": [{"lat": point[0], "lon": point[1]}]
            })

    response = requests.post(url, json=data, headers=headers, timeout=10)
    return response.json()


def can_exclude_point(point, start, end):
    answer = get_road(start, end, [point], severity="hard")
    if 'result' in answer:
        return True, "hard"

    return False, "none"


def is_point_near_endpoints(point, start, end, min_distance=50):
    dist_to_start = distance((point[1], point[0]), (start[1], start[0])).meters
    dist_to_end = distance((point[1], point[0]), (end[1], end[0])).meters

    return dist_to_start < min_distance or dist_to_end < min_distance


def run_scenario(bad_places):
    exec_points = []
    start, end = [37.615560, 55.752220], [37.620393, 55.790278]

    # Базовый маршрут
    print("=== БАЗОВЫЙ МАРШРУТ ===")
    answer = get_road(start, end, [], severity="soft")

    if 'result' not in answer:
        print("Ошибка при построении базового маршрута")
        return

    base_time = None
    base_geom = []

    for route in answer['result']:
        if route.get('algorithm') == "кратчайший" and 'ui_total_duration' in route:
            base_time = int(route['ui_total_duration'].split(' ')[0])
            for maneuver in route.get('maneuvers', []):
                if 'outcoming_path' in maneuver and 'geometry' in maneuver['outcoming_path']:
                    base_geom.extend(maneuver['outcoming_path']['geometry'])
            break

    if not base_time:
        print("Не удалось получить базовое время")
        return

    print(f"Базовый маршрут: {base_time} сек")

    valid_points = []

    for points_list in bad_places.values():
        for bad_point in points_list:
            point_coords = [bad_point['lat'], bad_point['lon']]

            # Проверяем что точка на маршруте
            if not is_point_near_route_simple(bad_point, base_geom):
                print(f"Точка [{point_coords[0]:.6f}, {point_coords[1]:.6f}] не на маршруте - пропускаем")
                continue

            # Проверяем что точка не близко к конечным точкам
            if is_point_near_endpoints(point_coords, start, end):
                print(
                    f"Точка [{point_coords[0]:.6f}, {point_coords[1]:.6f}] слишком близко к началу/концу - пропускаем")
                continue

            can_exclude, severity = can_exclude_point(point_coords, start, end)
            if can_exclude:
                valid_points.append({
                    "point": point_coords,
                    "weight": bad_point['weight']
                })
                print(f"Точка [{point_coords[0]:.6f}, {point_coords[1]:.6f}] может быть ИСКЛЮЧЕНА (hard)")
            else:
                print(f"Точка [{point_coords[0]:.6f}, {point_coords[1]:.6f}] не может быть исключена - пропускаем")

    if not valid_points: #Нет точек для исключения
        return

    # Рассчитываем начальный score
    total_w = sum(p['weight'] for p in valid_points)
    max_w = len(bad_places) * 10
    best_score = 0.7 * (base_time / base_time) + 0.3 * (total_w / max_w)
    best_count = len(valid_points)

    best_route = {
        'exec_points': [],  # Пока не исключаем точки
        'time': base_time,
        'score': best_score,
        'remaining_count': len(valid_points),
        'geometry': base_geom
    }

    print(f"\nНачальная оптимизация: {len(valid_points)} точек для исключения, score={best_score:.4f}")

    # Выбираем первую точку для исключения
    if valid_points:
        best_point_info = None
        best_new_score = float('inf')

        for point_info in valid_points:
            new_total_w = total_w - point_info['weight']
            new_score = 0.7 * (base_time / base_time) + 0.3 * (new_total_w / max_w)

            if new_score < best_new_score:
                best_new_score = new_score
                best_point_info = point_info

        if best_point_info:
            exec_points.append(best_point_info)
            print(f"Добавлена первая точка: [{best_point_info['point'][0]:.6f}, {best_point_info['point'][1]:.6f}]")

    # Оптимизация маршрута
    improved = True
    iteration = 0

    while improved and len(exec_points) < 25:
        iteration += 1
        improved = False

        print(f"\n=== ИТЕРАЦИЯ {iteration} ===")

        current_points = [info['point'] for info in exec_points]
        answer = get_road(start, end, current_points, severity="hard")

        if 'result' not in answer:
            print("Ошибка API при построении маршрута с исключениями")
            break

        for route in answer['result']:
            if route.get('algorithm') == "кратчайший" and 'ui_total_duration' in route:
                time = int(route['ui_total_duration'].split(' ')[0])
                geom = []
                for maneuver in route.get('maneuvers', []):
                    if 'outcoming_path' in maneuver and 'geometry' in maneuver['outcoming_path']:
                        geom.extend(maneuver['outcoming_path']['geometry'])

                # Находим оставшиеся точки которые МОЖНО исключить
                remaining_points = []
                for point_info in valid_points:
                    if point_info not in exec_points:
                        # Проверяем что точка все еще на маршруте и ее можно исключить
                        if is_point_near_route_simple(
                                {"lat": point_info['point'][0], "lon": point_info['point'][1]},
                                geom
                        ):
                            # Проверка на попадание точки в новый маршрут
                            can_exclude, _ = can_exclude_point(point_info['point'], start, end)
                            if can_exclude:
                                remaining_points.append(point_info)

                total_w = sum(p['weight'] for p in remaining_points)
                score = 0.7 * (time / base_time) + 0.3 * (total_w / (len(bad_places) * 10))

                # Проверяем изменение
                if score < best_score and time <= base_time * 1.3:

                    # Сохраняем текущий маршрут как лучший
                    best_route = {
                        'exec_points': exec_points.copy(),  # Копируем текущие исключенные точки
                        'time': time,
                        'score': score,
                        'remaining_count': len(remaining_points),
                        'geometry': geom
                    }

                    print(f"УЛУЧШЕНИЕ! Предыдущий score: {best_score:.4f}")
                    best_score = score
                    best_count = len(remaining_points)

                    # Выбираем следующую точку
                    if remaining_points:
                        best_point_info = None
                        best_new_score = float('inf')

                        for point_info in remaining_points:
                            new_total_w = total_w - point_info['weight']
                            new_score = 0.7 * (time / base_time) + 0.3 * (new_total_w / (len(bad_places) * 10))

                            if new_score < best_new_score:
                                best_new_score = new_score
                                best_point_info = point_info

                        if best_point_info:
                            exec_points.append(best_point_info)
                            improved = True
                            print(
                                f"Добавлена точка: [{best_point_info['point'][0]:.6f}, {best_point_info['point'][1]:.6f}]")
                    else:
                        return best_route
                else:
                    if score >= best_score:
                        print("Score не улучшился")
                    else:
                        print("Превышено время маршрута")
                    return best_route

    print(f"\n ФИНАЛЬНЫЙ РЕЗУЛЬТАТ:")
    print(f"   Можно исключить точек: {best_count}")
    print(f"   Базовое время: {base_time} сек")
    print(f"   Исключено точек: {len(exec_points)}")
    print(f"   Финальный score: {best_score:.4f}")
    if exec_points:
        print(f"   Исключенные точки:")
        for i, point_info in enumerate(exec_points, 1):
            print(f"     {i}. [{point_info['point'][0]:.6f}, {point_info['point'][1]:.6f}]")


# Сценарий для тестирования
scenario_geometry = {
    "geom1": [{"lon": 37.615538, "lat": 55.752228, "weight": 4}],
    "geom2": [{"lon": 37.614715, "lat": 55.752190, "weight": 6}],
    "geom3": [{"lon": 37.617791, "lat": 55.756098, "weight": 8}],
    "geom4": [{"lon": 37.618977, "lat": 55.756798, "weight": 2}],
    "geom5": [{"lon": 37.619947, "lat": 55.790297, "weight": 5}]
}

print('\n Лучший путь (json ответ): ', run_scenario(scenario_geometry))