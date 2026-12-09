//! Small, dependency-free 3D geometry for the analysis kernel.

use std::ops::{Add, Mul, Neg, Sub};

/// A point or direction in global coordinates (m).
#[derive(Clone, Copy, Debug, PartialEq, Default)]
pub struct Vec3 {
    pub x: f64,
    pub y: f64,
    pub z: f64,
}

impl Vec3 {
    pub const X: Vec3 = Vec3::new(1.0, 0.0, 0.0);
    pub const Y: Vec3 = Vec3::new(0.0, 1.0, 0.0);
    pub const Z: Vec3 = Vec3::new(0.0, 0.0, 1.0);

    pub const fn new(x: f64, y: f64, z: f64) -> Self {
        Vec3 { x, y, z }
    }

    pub const fn from_array(a: [f64; 3]) -> Self {
        Vec3::new(a[0], a[1], a[2])
    }

    pub const fn to_array(self) -> [f64; 3] {
        [self.x, self.y, self.z]
    }

    pub fn dot(self, o: Vec3) -> f64 {
        self.x * o.x + self.y * o.y + self.z * o.z
    }

    pub fn cross(self, o: Vec3) -> Vec3 {
        Vec3::new(self.y * o.z - self.z * o.y, self.z * o.x - self.x * o.z, self.x * o.y - self.y * o.x)
    }

    pub fn norm(self) -> f64 {
        self.dot(self).sqrt()
    }

    /// Unit vector, or `None` for a zero-length vector.
    pub fn normalized(self) -> Option<Vec3> {
        let n = self.norm();
        (n > 0.0).then(|| self * (1.0 / n))
    }
}

impl Add for Vec3 {
    type Output = Vec3;
    fn add(self, o: Vec3) -> Vec3 {
        Vec3::new(self.x + o.x, self.y + o.y, self.z + o.z)
    }
}

impl Sub for Vec3 {
    type Output = Vec3;
    fn sub(self, o: Vec3) -> Vec3 {
        Vec3::new(self.x - o.x, self.y - o.y, self.z - o.z)
    }
}

impl Mul<f64> for Vec3 {
    type Output = Vec3;
    fn mul(self, s: f64) -> Vec3 {
        Vec3::new(self.x * s, self.y * s, self.z * s)
    }
}

impl Neg for Vec3 {
    type Output = Vec3;
    fn neg(self) -> Vec3 {
        self * -1.0
    }
}

/// Members within this cosine of the global Z axis are treated as vertical.
pub const VERTICAL_COS: f64 = 0.999;

/// Local axes of a frame member from `p1` to `p2`, as rows `[x, y, z]`.
///
/// Same convention as the Python engine (`frame3d.Frame.axes`):
/// * local x runs from node 1 to node 2;
/// * horizontal and inclined members: local y = Z x x (horizontal), local z = x x y, so for a
///   horizontal member local z is global Z (up);
/// * vertical members: local y = global X and local z = x x y, which is global Y for a member
///   pointing up.
///
/// Unlike the Python code, local y of a nearly vertical member is made exactly orthogonal to
/// local x. For exactly vertical members, the only case the Python engine builds, the axes
/// are identical.
///
/// Returns `None` for a zero-length member.
pub fn member_axes(p1: Vec3, p2: Vec3) -> Option<[Vec3; 3]> {
    let x = (p2 - p1).normalized()?;
    let y = if x.z.abs() > VERTICAL_COS {
        (Vec3::X - x * x.dot(Vec3::X)).normalized()?
    } else {
        Vec3::Z.cross(x).normalized()?
    };
    let z = x.cross(y);
    Some([x, y, z])
}

#[cfg(test)]
mod tests {
    use super::*;

    fn close(a: Vec3, b: Vec3) -> bool {
        (a - b).norm() < 1e-12
    }

    #[test]
    fn horizontal_member_has_local_z_up() {
        let [x, y, z] = member_axes(Vec3::new(0.0, 0.0, 3.0), Vec3::new(4.0, 0.0, 3.0)).unwrap();
        assert!(close(x, Vec3::X));
        assert!(close(y, Vec3::Y));
        assert!(close(z, Vec3::Z));
    }

    #[test]
    fn column_has_local_y_along_global_x() {
        let [x, y, z] = member_axes(Vec3::default(), Vec3::new(0.0, 0.0, 3.0)).unwrap();
        assert!(close(x, Vec3::Z));
        assert!(close(y, Vec3::X));
        assert!(close(z, Vec3::Y));
    }

    #[test]
    fn inclined_member_axes_are_orthonormal() {
        let [x, y, z] = member_axes(Vec3::new(1.0, 2.0, 0.0), Vec3::new(4.0, -1.0, 5.0)).unwrap();
        for (a, b) in [(x, y), (y, z), (z, x)] {
            assert!(a.dot(b).abs() < 1e-12);
        }
        for v in [x, y, z] {
            assert!((v.norm() - 1.0).abs() < 1e-12);
        }
        assert!(y.z.abs() < 1e-12, "local y of an inclined member stays horizontal");
    }

    #[test]
    fn zero_length_member_has_no_axes() {
        assert!(member_axes(Vec3::X, Vec3::X).is_none());
    }
}
