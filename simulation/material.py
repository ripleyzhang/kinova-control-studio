"""Synthetic volumetric MSM and one-way blade reaction in SI units."""
from dataclasses import dataclass
from itertools import combinations, product
from typing import Protocol

import numpy as np


class MaterialEngine(Protocol):
    def step(self, previous_blade, blade, dt: float) -> dict: ...
    def snapshot(self) -> dict: ...


@dataclass(frozen=True)
class MaterialConfig:
    size: tuple = (0.08, 0.05, 0.03)
    left_length: float | None = None
    cells_per_half: tuple = (2, 3, 2)
    density: float = 1000
    stiffness: float = 110
    damping: float = 0.23
    bulk: float = 2000
    contact_stiffness: float = 450
    contact_damping: float = 0.35
    friction: float = 0.30
    cohesive_rest: float = 0.0008
    damage_extension: float = 0.001
    damage_time: float = 0.018
    separation: float = 0.003
    max_dt: float = 0.0005


# Six tetrahedra around the cube diagonal from corner 000 to 111.
TETS = ((0,4,6,7),(0,6,2,7),(0,2,3,7),(0,3,1,7),(0,1,5,7),(0,5,4,7))


def tetra_gradients(points):
    a, b, c, d = points.transpose(1, 0, 2)
    gb = np.cross(c-a, d-a) / 6
    gc = np.cross(d-a, b-a) / 6
    gd = np.cross(b-a, c-a) / 6
    return np.einsum("ij,ij->i", b-a, gb), np.stack((-gb-gc-gd, gb, gc, gd), axis=1)


class MSM:
    def __init__(self, config=MaterialConfig(), origin=(0, 0, 0)):
        self.config = config
        nx, ny, nz = config.cells_per_half
        sx, sy, sz = config.size
        nodes, tetra, edges, faces = [], [], set(), []
        for side in (-1, 1):
            start = len(nodes)
            left = sx/2 if config.left_length is None else config.left_length
            span = left if side < 0 else sx-left
            if span <= 0:
                raise ValueError("Invalid split length")
            for i,j,k in product(range(nx+1), range(ny+1), range(nz+1)):
                nodes.append((side*(config.cohesive_rest/2+i*span/nx), j*sy/ny-sy/2, k*sz/nz))
            def idx(i,j,k):
                return start+(i*(ny+1)+j)*(nz+1)+k
            faces.append([idx(0,j,k) for j,k in product(range(ny+1),range(nz+1))])
            for i,j,k in product(range(nx),range(ny),range(nz)):
                cell = [idx(i+a,j+b,k+c) for a,b,c in product(range(2),repeat=3)]
                edges.update(combinations(cell,2))
                tetra.extend([[cell[t] for t in tet] for tet in TETS])
        self.x = np.asarray(nodes)+origin
        self.v = np.zeros_like(self.x)
        self.tetra = np.asarray(tetra)
        self.rest_volume, _ = tetra_gradients(self.x[self.tetra])
        self.mass = np.zeros(len(nodes))
        for column in self.tetra.T:
            np.add.at(self.mass,column,np.abs(self.rest_volume)*config.density/4)
        self.cohesive = np.asarray(faces).T
        self.edges = np.asarray(sorted(edges)+list(map(tuple,self.cohesive)))
        a,b = self.edges.T
        self.rest = np.linalg.norm(self.x[b]-self.x[a],axis=1)
        self.damage = np.zeros(len(self.cohesive))
        self.mid = len(nodes)//2
        self.board = origin[2]
        self.force = np.zeros(3)
        self.moment = np.zeros(3)
        self.max_penetration = 0.0

    def step(self, previous_blade, blade, dt, *, capture=True):
        if not np.isfinite(dt) or not 0 < dt <= self.config.max_dt:
            raise ValueError("Invalid material timestep")
        c = self.config
        f = self.mass[:,None]*np.array([0,0,-9.81])
        a,b = self.edges.T
        d = self.x[b]-self.x[a]
        length = np.maximum(np.linalg.norm(d,axis=1),1e-10)
        n = d/length[:,None]
        r = len(self.damage)
        ca, cb = self.cohesive.T
        self.force[:] = 0
        self.moment[:] = 0
        self.max_penetration = 0.0
        if blade is not None:
            center = np.asarray(blade, dtype=float)
            prev = center if previous_blade is None else np.asarray(previous_blade, dtype=float)
            if center.shape != (3,) or prev.shape != (3,) or not np.isfinite([center,prev]).all():
                raise ValueError("Invalid blade pose")
            # Bounded aligned wedge. Swept vertical footprint checks each local bond.
            width = 0.003
            mid = (self.x[ca]+self.x[cb])/2
            local = ((np.minimum(self.x[ca,0],self.x[cb,0]) <= center[0]+width) &
                     (np.maximum(self.x[ca,0],self.x[cb,0]) >= center[0]-width) &
                     (np.abs(mid[:,1]-center[1]) < 0.032) &
                     (mid[:,2] >= min(center[2],prev[2])-0.001) &
                     (mid[:,2] < max(center[2],prev[2])+0.035))
            stretch = length[-r:]-self.rest[-r:]
            self.damage = np.minimum(1,self.damage+local*(stretch>c.damage_extension)*dt/c.damage_time)
            dz = self.x[:,2]-min(center[2],prev[2])
            half = np.minimum(width,np.maximum(0,dz)*0.55)
            dx = self.x[:,0]-center[0]
            pen = np.where((dz>0)&(dz<0.035)&(np.abs(self.x[:,1]-center[1])<0.032),
                           np.maximum(0,half-np.abs(dx)),0)
            sign = np.where(dx<0,-1,1)
            relative = self.v-(center-prev)/dt
            normal = np.where(pen>0,np.maximum(0,c.contact_stiffness*pen-c.contact_damping*relative[:,0]*sign),0)
            contact = np.zeros_like(self.x)
            contact[:,0] = normal*sign
            contact[:,1:] = -c.friction*normal[:,None]*relative[:,1:]/np.sqrt(0.0001+np.sum(relative[:,1:]**2,axis=1))[:,None]
            f += contact
            self.force = -contact.sum(axis=0)
            self.moment = -np.cross(self.x-center,contact).sum(axis=0)
            self.max_penetration = float(max(pen))
        spring = c.stiffness*(length-self.rest)+c.damping*np.einsum("ij,ij->i",self.v[b]-self.v[a],n)
        spring[-r:] *= 1-self.damage
        edge_force = spring[:,None]*n
        np.add.at(f,a,edge_force)
        np.add.at(f,b,-edge_force)
        vol, grad = tetra_gradients(self.x[self.tetra])
        pressure = -c.bulk*(vol/self.rest_volume-1)*np.sign(self.rest_volume)
        for i,column in enumerate(self.tetra.T):
            np.add.at(f,column,pressure[:,None]*grad[:,i])
        # Opposite interface nodes have unilateral compression even after fracture.
        gap = self.x[cb,0]-self.x[ca,0]
        repulsion = np.maximum(0,-gap)*c.contact_stiffness
        np.add.at(f[:,0],ca,-repulsion)
        np.add.at(f[:,0],cb,repulsion)
        depth = np.maximum(0,self.board-self.x[:,2])
        ground = np.where(depth>0,np.maximum(0,c.contact_stiffness*depth-c.contact_damping*self.v[:,2]),0)
        f[:,2] += ground
        f[:,:2] -= c.friction*ground[:,None]*self.v[:,:2]/np.sqrt(0.0001+np.sum(self.v[:,:2]**2,axis=1))[:,None]
        self.v += dt*f/self.mass[:,None]
        self.x += dt*self.v
        if not np.isfinite(self.x).all() or not np.isfinite(self.v).all():
            raise FloatingPointError("Nonfinite material state")
        return self.snapshot() if capture else None

    def snapshot(self):
        failed = int(np.count_nonzero(self.damage>=1))
        complete = failed == len(self.damage)
        ca,cb = self.cohesive.T
        gap = float(np.min(self.x[cb,0]-self.x[ca,0]))
        volume, _ = tetra_gradients(self.x[self.tetra])
        return {
            "volumeRatio":float(np.abs(volume).sum()/np.abs(self.rest_volume).sum()),
            "invertedTetrahedra":int(np.count_nonzero(volume*self.rest_volume<=0)),
            "nodesM":self.x.tolist(),"tetrahedra":self.tetra.tolist(),"damage":self.damage.tolist(),
            "failedBonds":failed,"componentMassKg":([float(self.mass[:self.mid].sum()),float(self.mass[self.mid:].sum())]
                if complete else [float(self.mass.sum())]),
            "separated":complete and gap>=self.config.separation,"minInterfaceGapM":gap,
            "reactionN":self.force.tolist(),"reactionNm":self.moment.tolist(),
            "bladePenetrationM":self.max_penetration,
        }
