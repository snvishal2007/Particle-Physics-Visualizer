const express = require('express');
const cors = require('cors');
const { Pool } = require('pg');
const redis = require('redis');
const axios = require('axios');
const http = require('http');

const app = express();
app.use(cors());
app.use(express.json());

const server = http.createServer(app);

// Connect to Redis for caching states if necessary
const redisClient = redis.createClient({ url: 'redis://localhost:6379' });
redisClient.on('error', (err) => console.log('Redis error (can be ignored if testing without docker):', err.message));
redisClient.connect().catch(() => {});

// Connect to Postgres
const pool = new Pool({
  user: 'postgres',
  host: 'localhost',
  database: 'antigravity',
  password: 'password',
  port: 5432,
});
pool.on('error', (err) => {
    console.log('Postgres error (can be ignored if testing without docker):', err.message);
});

// Create tables if they don't exist
pool.query(`
    CREATE TABLE IF NOT EXISTS simulations (
        id VARCHAR(255) PRIMARY KEY,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
`).catch(() => {});

const PYTHON_SERVICE = 'http://127.0.0.1:5000';

// API Routes
app.post('/api/simulations', async (req, res) => {
    try {
        const response = await axios.post(`${PYTHON_SERVICE}/api/simulation/start`);
        const sim_id = response.data.sim_id;
        
        // Save to Database
        try {
            await pool.query('INSERT INTO simulations (id) VALUES ($1)', [sim_id]);
        } catch (dbErr) {
            console.log("DB Insert failed, skipping...");
        }

        res.json({ id: sim_id });
    } catch (e) {
        console.error(e.message);
        res.status(500).json({ error: 'Failed to start simulation on Python engine' });
    }
});

app.delete('/api/simulations/:id', async (req, res) => {
    try {
        await axios.post(`${PYTHON_SERVICE}/api/simulation/${req.params.id}/stop`);
        res.json({ success: true });
    } catch (e) {
        console.error(e.message);
        res.status(500).json({ error: 'Failed to stop simulation' });
    }
});

const PORT = 3000;
server.listen(PORT, () => {
    console.log(`Node API Gateway running on port ${PORT}`);
});
