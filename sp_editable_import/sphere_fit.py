# SPDX-License-Identifier: GPL-3.0-or-later
"""Bake an inexpensive, rigid sphere proxy from a limb-like solid in cm.

Input is an independent mesh in a common rest space. No dependency on the Blender
scene, no per-frame fitting. The caller adds the requested surface margin once.
"""
import numpy as np


def _dot(a, b):
    return np.einsum('ij,ij->i', a, b)


def _nearest(center, faces, bound):
    """Largest centered sphere inside the mesh, capped by the sampled estimate."""
    # Eliminate triangles whose box lies outside the current radius.
    lo = np.minimum(np.minimum(faces[:, 0], faces[:, 1]), faces[:, 2])
    hi = np.maximum(np.maximum(faces[:, 0], faces[:, 1]), faces[:, 2])
    gap = np.maximum(0., np.maximum(lo-center, center-hi))
    candidates = faces[_dot(gap, gap) < bound*bound]
    if not len(candidates):
        return bound
    a, b, c = (candidates-center).transpose(1, 0, 2)
    normal = np.cross(b-a, c-a)
    inside = np.ones(len(a), dtype=bool)
    best = bound*bound
    for p, q in ((a,b), (b,c), (c,a)):
        v = q-p
        t = np.clip(-_dot(p, v)/np.maximum(_dot(v, v), 1.e-30), 0., 1.)
        edge = p + t[:,None]*v
        best = min(best, _dot(edge,edge).min())
        inside &= _dot(np.cross(p,q),normal) >= 0.
    if inside.any():
        planes = _dot(a,normal)**2 / np.maximum(_dot(normal,normal), 1.e-30)
        best = min(best, planes[inside].min())
    return float(np.sqrt(best))


def _section_centers(points, triangles, span):
    """Intersect triangles with planes along the longest principal axis."""
    x = points[:,0]
    edges = x[triangles]
    first, last = edges.min(axis=1), edges.max(axis=1)
    low, high = x.min(), x.max()
    # Include ideal capsule poles and mid-section even with a coarse grid.
    cut = .5 * min(span)
    samples = np.unique(np.r_[np.linspace(low,high,51)[1:-1],low+cut,high-cut])
    centers = []
    for plane in samples:
        crossing = (first <= plane) & (last > plane)
        ids = triangles[crossing]
        if len(ids) < 3:
            continue
        ordered = np.take_along_axis(ids, np.argsort(edges[crossing],axis=1),axis=1)
        a,b,c = points[ordered].transpose(1,0,2)
        def hit(p,q):
            t = (plane-p[:,0])/(q[:,0]-p[:,0])
            return p[:,1:] + t[:,None]*(q[:,1:]-p[:,1:])
        u = hit(a,c)
        before = (b[:,0] > plane)[:,None]
        v = hit(np.where(before,a,b),np.where(before,b,c))
        mid = .5*(np.minimum(u.min(axis=0),v.min(axis=0)) +
                  np.maximum(u.max(axis=0),v.max(axis=0)))
        # Ray parity removes centers in a gap or in the hole of a ring.
        mask = (u[:,1]>mid[1]) != (v[:,1]>mid[1])
        t = (mid[1]-u[mask,1])/(v[mask,1]-u[mask,1])
        hits = u[mask,0]+t*(v[mask,0]-u[mask,0])
        if np.count_nonzero(hits > mid[0]) % 2 and np.count_nonzero(hits < mid[0]) % 2:
            centers.append((plane, *mid))
    return np.asarray(centers)


def fit_spheres(points, triangles, max_spheres=4):
    """Return up to eight (x, y, z, radius) tuples, all in the input cm space."""
    p = np.asarray(points,dtype=np.float64)
    f = np.asarray(triangles)
    if not isinstance(max_spheres,(int,np.integer)) or not 1 <= max_spheres <= 8:
        raise ValueError('碰撞球预算应为 1 到 8')
    if (p.ndim!=2 or p.shape[1]!=3 or len(p)<4 or not np.isfinite(p).all() or
            f.ndim!=2 or f.shape[1]!=3 or len(f)<4 or f.dtype.kind not in 'iu'
            or f.min()<0 or f.max()>=len(p)):
        raise ValueError('碰撞物体的顶点或三角面数据无效，请使用实体网格')
    faces = p[f]
    cross = np.cross(faces[:,1]-faces[:,0],faces[:,2]-faces[:,0])
    area = np.sqrt(_dot(cross,cross))
    good = area>1.e-12
    if not np.isfinite(area).all() or np.count_nonzero(good)<4:
        raise ValueError('碰撞网格的有效三角面太少')
    if not good.all():
        faces, f, area = faces[good], f[good], area[good]
    # Stratified area samples avoid overweighting densely triangulated details.
    cdf = area.cumsum()
    seq = np.arange(4096)+.5
    ids = np.searchsorted(cdf, cdf[-1]*(seq/len(seq)))
    u,v = np.sqrt(np.mod(seq*.7548776662466927,1.)), np.mod(seq*.5698402909980532,1.)
    weights = np.column_stack((1-u, u*(1.-v), u*v))
    surface = np.einsum('ij,ijk->ik',weights,faces[ids])
    origin = surface.mean(axis=0)
    _, frame = np.linalg.eigh(np.cov((surface-origin).T))
    frame = frame[:,::-1]
    used = np.zeros(len(p),dtype=bool)
    used[f] = True
    local = (p-origin) @ frame
    span = np.ptp(local[used],axis=0)
    if span.min() < max(.001, .12*np.median(span)):
        raise ValueError('碰撞物体过薄，请指定有厚度的封闭物体')
    # Loose vertices must not shift cut planes or inflate a sphere.
    local[~used] = 0.
    centers = _section_centers(local,f,span)
    if not len(centers):
        raise ValueError('未找到内部截面，请指定一个独立、封闭的实体网格')
    low, high = local[used].min(axis=0),local[used].max(axis=0)
    extent = np.minimum(centers-low, high-centers).min(axis=1)
    centers = centers @ frame.T + origin
    distances = np.linalg.norm(centers[:,None,:]-surface[None,:,:],axis=2)
    radii = np.minimum(distances.min(axis=1),extent)
    # Minimize the squared uncovered surface gap. Coordinate refinement moves
    # earlier picks out of the way of later ones on long cylindrical segments.
    costs = np.maximum(distances-radii[:,None],0.)**2
    chosen = []
    loss = np.full(len(surface),np.inf)
    for _ in range(max_spheres):
        scores = np.minimum(loss,costs).mean(axis=1)
        pick = int(scores.argmin())
        if chosen and (pick in chosen or loss.mean()-scores[pick]<(.003*span.min())**2):
            break
        chosen.append(pick)
        if len(chosen)>1:
            for _ in range(3):
                prev = chosen.copy()
                for j in range(len(chosen)):
                    others = costs[chosen[:j]+chosen[j+1:]].min(axis=0)
                    best = int(np.minimum(others,costs).sum(axis=1).argmin())
                    if best not in chosen:
                        chosen[j] = best
                if prev == chosen:
                    break
        loss = costs[chosen].min(axis=0)
        if loss.mean() < (.006*span.min())**2:
            break
    spheres = []
    for i in sorted(chosen):
        radius = _nearest(centers[i],faces,radii[i])
        if radius > 1.e-4:
            spheres.append(tuple(map(float,centers[i]))+(radius,))
    if not spheres:
        raise ValueError('物体内部没有可用的碰撞体积')
    return spheres
