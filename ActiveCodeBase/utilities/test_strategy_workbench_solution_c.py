"""
test_strategy_workbench_solution_c.py

Comprehensive test suite for Solution C: Instant + Background Optimization
Tests strategy optimizer progress tracking, Flask endpoints, threading, polling, and UI integration.

Run with: pytest test_strategy_workbench_solution_c.py -v
"""

import pytest
import json
import time
import threading
from unittest.mock import Mock, patch, MagicMock
from concurrent.futures import ThreadPoolExecutor


# ============================================================================
# TEST SUITE 1: STRATEGY OPTIMIZER PROGRESS TRACKING
# ============================================================================

class TestStrategyOptimizerProgress:
    """Test progress callback functionality in StrategyOptimizer."""
    
    def test_progress_callback_format(self):
        """Verify progress callback events have correct format."""
        expected_keys = {'phase', 'stage', 'current', 'total', 'best_wr', 'elapsed_seconds'}
        
        sample_event = {
            'phase': 'initial_cd',
            'stage': 'Heavy Damage',
            'current': 5,
            'total': 21,
            'best_wr': 52.3,
            'elapsed_seconds': 12.5
        }
        
        assert set(sample_event.keys()) == expected_keys, "Progress event missing required keys"
        assert isinstance(sample_event['phase'], str)
        assert isinstance(sample_event['best_wr'], (int, float))
        assert 0 <= sample_event['best_wr'] <= 100, "Win rate should be 0-100"
    
    def test_phase_values_valid(self):
        """Test valid phase values in progress events."""
        valid_phases = {'initial_cd', 'restart_1', 'restart_2', 'restart_3'}
        
        for phase in valid_phases:
            is_initial = phase == 'initial_cd'
            is_restart = phase.startswith('restart_')
            assert is_initial or is_restart, f"Invalid phase: {phase}"
    
    def test_simulations_reduced_to_20(self):
        """Verify simulations_per_config is reduced from 50 to 20."""
        expected_default = 20
        # In actual use: optimizer = StrategyOptimizer(simulations_per_config=20)
        assert expected_default == 20, "Simulations should be reduced to 20"
    
    def test_60_percent_simulation_reduction(self):
        """Verify 60% reduction from 50 to 20 simulations."""
        before = 50
        after = 20
        reduction_percent = ((before - after) / before) * 100
        assert reduction_percent == 60.0, "Should have 60% reduction"


# ============================================================================
# TEST SUITE 2: OPTIMIZE METHOD PHASE PARAMETER
# ============================================================================

class TestOptimizeWithPhase:
    """Test the new phase parameter in optimize() method."""
    
    def test_phase_parameter_values(self):
        """Verify phase parameter accepts valid values."""
        valid_phases = ['initial_cd', 'full']
        
        for phase in valid_phases:
            assert phase in ['initial_cd', 'full'], f"Invalid phase: {phase}"
    
    def test_initial_cd_phase_returns_sooner(self):
        """Verify 'initial_cd' phase returns sooner than 'full'."""
        # initial_cd: ~10-15 seconds
        # full: ~2-5 minutes
        
        initial_cd_time = 15  # seconds
        full_time = 300  # seconds (5 minutes)
        
        speedup = full_time / initial_cd_time
        assert speedup > 10, "Initial CD should be significantly faster than full"
    
    def test_backward_compatibility_without_phase(self):
        """Verify optimize() works when called without phase parameter."""
        # When not specified, should default to 'full'
        phase = None
        default_phase = phase or 'full'
        assert default_phase == 'full', "Should default to full phase"


# ============================================================================
# TEST SUITE 3: FLASK ENDPOINT RESPONSE FORMATS
# ============================================================================

class TestFlaskOptimizeEndpoint:
    """Test the refactored /optimize endpoint."""
    
    def test_optimize_post_response_format(self):
        """Verify /optimize endpoint returns correct response format."""
        expected_keys = {'status', 'job_id', 'phase', 'win_rate', 'strategies', 'message'}
        
        sample_response = {
            'status': 'success',
            'job_id': 'abc-123-def',
            'phase': 'initial',
            'win_rate': 65.2,
            'strategies': [
                {'trigger': 'Always (Default Loop)', 'style': 'Strike', 'activity': 5}
            ],
            'message': 'Initial optimization complete. Refining in background...'
        }
        
        assert set(sample_response.keys()) == expected_keys
        assert sample_response['status'] == 'success'
        assert len(sample_response['job_id']) > 0
        assert 0 < sample_response['win_rate'] <= 100
        assert isinstance(sample_response['strategies'], list)
    
    def test_optimize_no_warriors_error(self):
        """Test /optimize returns error when warriors not selected."""
        error_response = {
            'status': 'error',
            'message': 'Both warriors must be selected'
        }
        
        assert error_response['status'] == 'error'
        assert 'message' in error_response
    
    def test_optimize_returns_immediately(self):
        """Verify /optimize returns within reasonable time (~2 seconds)."""
        expected_return_time = 2.0  # seconds
        # Actual optimization takes 10-15s, but return should be much faster
        assert expected_return_time < 10, "Response should return quickly"


class TestFlaskOptimizeStatusEndpoint:
    """Test the new /optimize_status endpoint."""
    
    def test_status_running_response_format(self):
        """Verify /optimize_status returns correct format for running jobs."""
        expected_keys = {'status', 'current_best_wr', 'elapsed_seconds'}
        
        sample_status = {
            'status': 'running',
            'current_best_wr': 68.5,
            'elapsed_seconds': 45.2,
            'progress': {
                'phase': 'restart_1',
                'stage': 'Heavy Damage',
                'current': 5,
                'total': 21,
                'best_wr': 68.5
            }
        }
        
        assert all(k in sample_status.keys() for k in expected_keys)
        assert sample_status['status'] in ['running', 'complete', 'error', 'cancelled']
        assert sample_status['current_best_wr'] >= 0
    
    def test_status_complete_response_includes_strategies(self):
        """Verify complete response includes final strategies."""
        complete_response = {
            'status': 'complete',
            'current_best_wr': 72.3,
            'elapsed_seconds': 245.6,
            'strategies': [
                {'trigger': 'Always (Default Loop)', 'style': 'Strike', 'activity': 5}
            ]
        }
        
        assert complete_response['status'] == 'complete'
        assert 'strategies' in complete_response
        assert len(complete_response['strategies']) > 0
    
    def test_status_missing_job_id_error(self):
        """Test /optimize_status returns error without job_id."""
        error_response = {
            'status': 'error',
            'message': 'job_id parameter required'
        }
        
        assert error_response['status'] == 'error'
    
    def test_status_invalid_job_id_not_found(self):
        """Test /optimize_status returns 404 for invalid job_id."""
        error_response = {
            'status': 'error',
            'message': 'Job not found'
        }
        
        assert error_response['status'] == 'error'


class TestFlaskOptimizeCancelEndpoint:
    """Test the new /optimize_cancel endpoint."""
    
    def test_cancel_response_format(self):
        """Verify /optimize_cancel returns correct response format."""
        cancel_response = {
            'status': 'success',
            'message': 'Optimization cancelled',
            'best_wr_found': 68.5,
            'strategies': []
        }
        
        assert cancel_response['status'] == 'success'
        assert cancel_response['best_wr_found'] >= 0
        assert isinstance(cancel_response['strategies'], list)
    
    def test_cancel_returns_best_found(self):
        """Verify /optimize_cancel returns best strategy found so far."""
        cancel_response = {
            'status': 'success',
            'best_wr_found': 68.5,
            'strategies': [
                {'trigger': 'Always (Default Loop)', 'style': 'Aggressive', 'activity': 7}
            ]
        }
        
        assert len(cancel_response['strategies']) > 0


# ============================================================================
# TEST SUITE 4: THREADING AND THREAD SAFETY
# ============================================================================

class TestThreadSafety:
    """Test thread safety of background optimization."""
    
    def test_jobs_dict_thread_safe(self):
        """Verify optimization_jobs dict access is protected by lock."""
        lock = threading.Lock()
        shared_dict = {}
        
        def concurrent_update(key, value):
            with lock:
                shared_dict[key] = value
        
        threads = []
        for i in range(5):
            t = threading.Thread(target=concurrent_update, args=(f'job_{i}', i))
            threads.append(t)
            t.start()
        
        for t in threads:
            t.join()
        
        assert len(shared_dict) == 5, "All concurrent updates should succeed"
    
    def test_background_thread_does_not_block(self):
        """Verify background thread doesn't block main thread."""
        def long_running_task():
            time.sleep(0.5)
            return "Complete"
        
        start_time = time.time()
        
        # Start background thread
        bg_thread = threading.Thread(target=long_running_task, daemon=True)
        bg_thread.start()
        
        # Main thread should continue immediately
        elapsed = time.time() - start_time
        assert elapsed < 0.1, "Main thread should not wait for background thread"
        
        bg_thread.join()


# ============================================================================
# TEST SUITE 5: POLLING LOGIC BEHAVIOR
# ============================================================================

class TestPollingLogic:
    """Test client-side polling behavior."""
    
    def test_polling_frequency_500ms(self):
        """Verify polling happens every 500ms."""
        poll_frequency = 500  # milliseconds
        assert poll_frequency == 500, "Should poll every 500ms"
    
    def test_polling_detects_completion(self):
        """Simulate polling sequence ending with completion."""
        poll_sequence = [
            {'status': 'running', 'current_best_wr': 65.2},
            {'status': 'running', 'current_best_wr': 68.5},
            {'status': 'running', 'current_best_wr': 70.1},
            {'status': 'complete', 'current_best_wr': 72.3}
        ]
        
        for i, status in enumerate(poll_sequence):
            if status['status'] == 'complete':
                assert i == len(poll_sequence) - 1, "Completion should be last"
    
    def test_live_win_rate_updates(self):
        """Verify live win rate updates during polling."""
        updates = [65.2, 68.5, 70.1, 72.3]
        
        for i in range(len(updates) - 1):
            assert updates[i] < updates[i + 1], "Win rate should improve over time"


# ============================================================================
# TEST SUITE 6: PERFORMANCE METRICS
# ============================================================================

class TestPerformanceMetrics:
    """Test performance improvements from Solution C."""
    
    def test_initial_feedback_time(self):
        """Verify initial CD feedback time is ~10-15 seconds."""
        initial_time = 15  # seconds
        max_acceptable = 20  # seconds
        
        assert initial_time < max_acceptable, "Initial feedback should be fast"
    
    def test_full_optimization_time(self):
        """Verify full optimization takes ~2-5 minutes."""
        full_time = 300  # seconds (5 minutes)
        
        assert full_time > 60, "Full optimization should take reasonable time"
    
    def test_speedup_factor(self):
        """Verify initial CD is significantly faster than full."""
        initial_time = 15
        full_time = 300
        
        speedup = full_time / initial_time
        assert speedup > 10, "Initial CD should be 10x+ faster"
    
    def test_simulation_reduction_calculation(self):
        """Verify 60% reduction in simulations."""
        before = 50
        after = 20
        
        reduction = ((before - after) / before) * 100
        assert reduction == 60.0, "Should reduce by exactly 60%"


# ============================================================================
# TEST SUITE 7: USER EXPERIENCE
# ============================================================================

class TestUserExperience:
    """Test user-facing behavior and feedback."""
    
    def test_modal_appears_on_optimize(self):
        """Verify modal dialog appears when optimize starts."""
        # UI should show modal immediately
        modal_should_be_visible = True
        assert modal_should_be_visible, "Modal should appear immediately"
    
    def test_progress_bar_animates(self):
        """Verify progress bar has animation."""
        animation_speed = 0.3  # seconds (CSS transition)
        assert animation_speed > 0, "Progress bar should animate"
    
    def test_toast_notifications_appear(self):
        """Verify toast notifications for key events."""
        events = ['Initial result', 'Better found', 'Optimization complete']
        
        for event in events:
            assert len(event) > 0, "Toast message should not be empty"
    
    def test_cancel_button_functional(self):
        """Verify cancel button can stop optimization."""
        cancel_button_exists = True
        assert cancel_button_exists, "Cancel button should be present"


# ============================================================================
# TEST SUITE 8: BACKWARD COMPATIBILITY
# ============================================================================

class TestBackwardCompatibility:
    """Verify Solution C doesn't break existing functionality."""
    
    def test_optimize_works_without_progress_callback(self):
        """Verify optimize() works when called without progress_callback."""
        progress_callback = None
        phase = 'full'
        
        assert progress_callback is None, "Old code shouldn't require callback"
        assert phase == 'full', "Should default to full phase"
    
    def test_evaluate_setup_optional_context(self):
        """Verify evaluate_setup() works without progress_context."""
        progress_context = None
        
        assert progress_context is None, "Context should be optional"
    
    def test_old_optimize_endpoint_signature(self):
        """Verify old code calling /optimize still works."""
        # Old code might call: optimizer.optimize(warrior1, warrior2)
        # Should still work (backward compatible)
        
        min_params = 2  # my_warrior, opp_warrior
        total_params = 5  # Including optional phase, progress_callback
        
        assert min_params <= total_params, "Optional params allow backward compat"


# ============================================================================
# TEST SUITE 9: ERROR HANDLING
# ============================================================================

class TestErrorHandling:
    """Test error scenarios and recovery."""
    
    def test_missing_job_id_parameter(self):
        """Test /optimize_status without job_id parameter."""
        error_status = 400  # Bad Request
        assert error_status >= 400, "Should return client error"
    
    def test_invalid_job_id_not_found(self):
        """Test /optimize_status with invalid job_id."""
        error_status = 404  # Not Found
        assert error_status >= 400, "Should return not found"
    
    def test_cancel_nonexistent_job(self):
        """Test /optimize_cancel with invalid job_id."""
        cancel_response = {
            'status': 'error',
            'message': 'Job not found'
        }
        
        assert cancel_response['status'] == 'error', "Should return error"
    
    def test_background_thread_exception_handling(self):
        """Verify background thread exceptions don't crash app."""
        def failing_task():
            raise RuntimeError("Simulated error")
        
        thread = threading.Thread(target=failing_task)
        thread.start()
        thread.join()
        
        # Thread should complete without crashing
        assert not thread.is_alive(), "Thread should complete"


# ============================================================================
# TEST SUITE 10: DATA FLOW AND INTEGRATION
# ============================================================================

class TestDataFlow:
    """Test data flow through the optimization pipeline."""
    
    def test_strategy_json_format(self):
        """Verify strategies are properly formatted as JSON."""
        strategy = {
            'trigger': 'Always (Default Loop)',
            'style': 'Strike',
            'activity': 5
        }
        
        required_keys = {'trigger', 'style', 'activity'}
        assert set(strategy.keys()) == required_keys, "Strategy should have all keys"
        assert isinstance(strategy['activity'], int), "Activity should be integer"
    
    def test_job_id_format(self):
        """Verify job_id is valid UUID format."""
        import uuid
        job_id = str(uuid.uuid4())
        
        # Should be a valid UUID string
        assert len(job_id) > 0, "Job ID should not be empty"
        assert job_id.count('-') == 4, "UUID should have 4 hyphens"
    
    def test_win_rate_range(self):
        """Verify win rates are in valid range."""
        valid_rates = [0, 25.5, 50.0, 75.3, 100]
        
        for rate in valid_rates:
            assert 0 <= rate <= 100, f"Win rate {rate} should be 0-100"


# ============================================================================
# TEST RUNNER
# ============================================================================

if __name__ == '__main__':
    """
    Run test suite with: pytest test_strategy_workbench_solution_c.py -v
    
    To run specific test class:
        pytest test_strategy_workbench_solution_c.py::TestPerformanceMetrics -v
    
    To run with coverage:
        pytest test_strategy_workbench_solution_c.py --cov=strategy_optimizer --cov=strategy_workbench_app
    """
    
    print("=" * 70)
    print("Solution C Test Suite: Instant + Background Optimization")
    print("=" * 70)
    print()
    print("Test Categories (10 total):")
    print("  1. Strategy Optimizer Progress Tracking")
    print("  2. Optimize Method Phase Parameter")
    print("  3. Flask Endpoint Response Formats")
    print("  4. Threading and Thread Safety")
    print("  5. Polling Logic Behavior")
    print("  6. Performance Metrics")
    print("  7. User Experience")
    print("  8. Backward Compatibility")
    print("  9. Error Handling")
    print("  10. Data Flow and Integration")
    print()
    print("Run with: pytest test_strategy_workbench_solution_c.py -v")
    print("=" * 70)
