from flask import Flask, jsonify, request
from flask_socketio import SocketIO
from flask_cors import CORS
import eventlet
import numpy as np
import redis
import json
import uuid

# Use eventlet for async SocketIO
eventlet.monkey_patch()

app = Flask(__name__)
CORS(app)
socketio = SocketIO(app, cors_allowed_origins="*", async_mode='eventlet')

try:
    r = redis.Redis(host='localhost', port=6379, db=0, decode_responses=True)
except Exception as e:
    print("Warning: Redis not connected.")

# Physics constants
G = 6.67430e-11 * 1e15 # Scaled up for visual simulation limits
TIME_STEP = 0.016 # ~60fps step length
SOFTENING = 5.0 # Softening parameter to prevent infinite acceleration at r=0

simulations = {} 

class Simulation:
    def __init__(self, sim_id, n_particles=100):
        self.sim_id = sim_id
        # Random spherical distribution within bounds (-50 to 50)
        self.positions = (np.random.rand(n_particles, 3) - 0.5) * 100.0
        # Initialize with minor random velocities to start stable orbit mixing
        self.velocities = (np.random.rand(n_particles, 3) - 0.5) * 2.0
        
        # 50% positive mass, 50% negative (antigravity) mass
        half = n_particles // 2
        m_pos = np.ones(n_particles - half) * 1.0 # arbitrary mass units
        m_neg = -np.ones(half) * 1.0
        self.masses = np.concatenate((m_pos, m_neg))
        
        self.running = False
        
    def step(self):
        """Vectorized N-Body gravity calculation"""
        pos = self.positions
        mass = self.masses
        
        # Calculate pairwise displacement vectors dx_ij = pos_i - pos_j
        # pos[:, np.newaxis, :] => shape (N, 1, 3)
        # pos[np.newaxis, :, :] => shape (1, N, 3)
        dx = pos[:, np.newaxis, :] - pos[np.newaxis, :, :] # Output shape: (N, N, 3)
        
        # Squared distances
        r2 = np.sum(dx**2, axis=-1) + SOFTENING**2 # Shape: (N, N)
        r3 = r2 * np.sqrt(r2) # Shape: (N, N)
        
        # Acceleration  a_i = -G * SUM_j ( m_j * dx_ij / r_ij^3 )
        # Using numpy advanced broadcasting: 
        acc = -G * (dx * (mass[np.newaxis, :, np.newaxis] / r3[:, :, np.newaxis])).sum(axis=1) # Shape (N, 3)
        
        # Boundary collision logic (soft bounce within a 200x200x200 box to keep particles visible)
        mask_out_bounds = np.abs(self.positions) > 100
        self.velocities[mask_out_bounds] *= -0.5 # bounce and lose velocity
        self.positions = np.clip(self.positions, -100, 100)
        
        # Update kinematics
        self.velocities += acc * TIME_STEP
        self.positions += self.velocities * TIME_STEP
        
        # Analyze metrics
        # Kinetic Energy (approximated for metric tracing)
        v2 = np.sum(self.velocities**2, axis=-1)
        kinetic = 0.5 * np.sum(np.abs(self.masses) * v2) 
        
        # Return state
        return {
            'sim_id': self.sim_id,
            'positions': self.positions.tolist(),
            'masses': self.masses.tolist(),
            'metric_ke': float(kinetic)
        }

def run_simulation(sim_id):
    sim = simulations[sim_id]
    print(f"Started simulation loop for {sim_id}")
    while sim.running:
        state = sim.step()
        socketio.emit('sim_update', state, to=sim_id)
        
        # Cache current state in Redis for any new joining clients
        try:
            r.setex(f"sim_state:{sim_id}", 10, json.dumps(state))
        except:
            pass
            
        socketio.sleep(TIME_STEP)
    print(f"Ended simulation loop for {sim_id}")

@app.route('/api/simulation/start', methods=['POST'])
def start_sim():
    sim_id = str(uuid.uuid4())
    sim = Simulation(sim_id)
    sim.running = True
    simulations[sim_id] = sim
    socketio.start_background_task(run_simulation, sim_id)
    return jsonify({"sim_id": sim_id, "status": "started"})

@app.route('/api/simulation/<sim_id>/stop', methods=['POST'])
def stop_sim(sim_id):
    if sim_id in simulations:
        simulations[sim_id].running = False
        return jsonify({"status": "stopped"})
    return jsonify({"error": "not found"}), 404
    
@app.route('/api/simulation/<sim_id>/status', methods=['GET'])
def sim_status(sim_id):
    if sim_id in simulations:
        return jsonify({"running": simulations[sim_id].running})
    return jsonify({"error": "not found"}), 404

@socketio.on('join_sim')
def on_join(data):
    sim_id = data.get('sim_id')
    socketio.server.enter_room(request.sid, sim_id)
    print(f"Client {request.sid} joined room {sim_id}")

if __name__ == '__main__':
    socketio.run(app, host='0.0.0.0', port=5000, debug=True)
