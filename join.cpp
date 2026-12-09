// Final solid operation for two independently rendered binary STL operands.
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <limits>
#include <manifold/manifold.h>
#include <map>
#include <stdexcept>
#include <string>
using namespace manifold;
using Point = std::array<float, 3>;
static_assert(sizeof(Point) == 12 && sizeof(float) == 4);
#if __BYTE_ORDER__ != __ORDER_LITTLE_ENDIAN__
#error Binary STL requires little endian on this build
#endif

void require(bool ok, const std::string &msg) {
  if (!ok)
    throw std::runtime_error(msg);
}
template <class T> void get(std::istream &f, T &x) {
  f.read(reinterpret_cast<char *>(&x), sizeof x);
  require(bool(f), "Неполный STL");
}
template <class T> void put(std::ostream &f, const T &x) {
  f.write(reinterpret_cast<const char *>(&x), sizeof x);
}
Point normal(Point a, Point b, Point c) {
  double u[3], v[3], n[3];
  for (int i = 0; i < 3; i++) {
    u[i] = double(b[i]) - a[i];
    v[i] = double(c[i]) - a[i];
  }
  for (int i = 0; i < 3; i++)
    n[i] = u[(i + 1) % 3] * v[(i + 2) % 3] - v[(i + 1) % 3] * u[(i + 2) % 3];
  double len = std::hypot(n[0], n[1], n[2]);
  require(len > 0 && std::isfinite(len),
          "Вырожденная грань STL. Попробуйте полный рендер.");
  return {float(n[0] / len), float(n[1] / len), float(n[2] / len)};
}
Manifold load(const char *path) {
  std::ifstream f(path, std::ios::binary | std::ios::ate);
  auto bytes = f.tellg();
  f.seekg(80);
  uint32_t count;
  get(f, count);
  require(count && bytes == std::streamoff(84 + 50ULL * count),
          "Некорректный размер STL");
  MeshGL64 mesh;
  std::map<Point, uint64_t> ids;
  std::map<std::pair<uint64_t, uint64_t>, unsigned> edges;
  for (uint32_t t = 0; t < count; t++) {
    Point unused, p[3];
    get(f, unused);
    for (auto &q : p) {
      get(f, q);
      for (float x : q)
        require(std::isfinite(x), "Некорректная координата STL");
      auto [it, added] = ids.emplace(q, ids.size());
      if (added)
        mesh.vertProperties.insert(mesh.vertProperties.end(), q.begin(),
                                   q.end());
      mesh.triVerts.push_back(it->second);
    }
    for (int k = 0; k < 3; k++) {
      auto a = ids.at(p[k]), b = ids.at(p[(k + 1) % 3]);
      auto &mask = edges[std::minmax(a, b)];
      unsigned bit = a < b ? 1 : 2;
      require(!(mask & bit), "Ребро STL имеет повторную грань");
      mask |= bit;
    }
    normal(p[0], p[1], p[2]);
    uint16_t attr;
    get(f, attr);
  }
  for (auto &edge : edges)
    require(edge.second == 3, "Незамкнутая сетка STL");
  Manifold solid(mesh);
  require(solid.Status() == Manifold::Error::NoError && solid.Volume() > 0,
          "Сетка не образует замкнутое тело. Используйте полный рендер.");
  return solid;
}
void writeChecked(const char *path, const Manifold &solid) {
  require(solid.Status() == Manifold::Error::NoError && !solid.IsEmpty(),
          "Результат пуст или операция не удалась");
  auto m = solid.GetMeshGL64();
  require(m.NumTri() <= UINT32_MAX, "Слишком много граней");
  std::ofstream f(path, std::ios::binary);
  char header[80] = "PallasCluster / Manifold";
  put(f, header);
  put(f, uint32_t(m.NumTri()));
  uint32_t written = 0;
  for (size_t t = 0; t < m.NumTri(); t++) {
    Point p[3];
    for (int j = 0; j < 3; j++)
      for (int k = 0; k < 3; k++)
        p[j][k] =
            float(m.vertProperties[m.numProp * m.triVerts[3 * t + j] + k]);
    if (p[0] == p[1] || p[1] == p[2] || p[2] == p[0])
      continue;
    written++;
    put(f, normal(p[0], p[1], p[2]));
    for (auto &q : p)
      put(f, q);
    put(f, uint16_t(0));
  }
  f.seekp(80);
  put(f, written);
  f.close();
  require(bool(f), "Не удалось записать STL");
  // Check the actual float32 file after rounding, before the client commits it.
  auto check = load(path);
  require(std::abs(check.Volume() - solid.Volume()) <= 1e-5 * solid.Volume(),
          "Потеря точности при записи STL");
  std::cout << std::setprecision(10) << written << " " << check.Volume()
            << "\n";
}
void save(const char *path, const Manifold &solid) {
  try {
    writeChecked(path, solid);
  } catch (const std::runtime_error &) {
    if (solid.IsEmpty() || solid.Status() != Manifold::Error::NoError)
      throw;
    // Remove slivers below binary STL precision, then revalidate the rounded
    // mesh.
    double tol =
        solid.BoundingBox().Scale() * std::numeric_limits<float>::epsilon();
    auto clean = solid.Simplify(tol);
    require(std::abs(clean.Volume() - solid.Volume()) <= 1e-5 * solid.Volume(),
            "Упрощение меняет объём. Используйте полный рендер.");
    std::cout << "simplified " << tol << " ";
    writeChecked(path, clean);
  }
}
int main(int argc, char **argv) {
  try {
    require(argc == 5, "mesh-join OP A.stl B.stl OUT.stl");
    std::string op = argv[1];
    Manifold a = load(argv[2]), b = load(argv[3]);
    if (op == "union")
      save(argv[4], a + b);
    else if (op == "difference")
      save(argv[4], a - b);
    else if (op == "intersection")
      save(argv[4], a ^ b);
    else if (op == "hull")
      save(argv[4], Manifold::Hull(std::vector<Manifold>{a, b}));
    else
      throw std::runtime_error("Неизвестная операция");
    return 0;
  } catch (const std::exception &e) {
    std::cerr << e.what() << "\n";
    return 1;
  }
}
