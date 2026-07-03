# autograder/views.py
import os
import logging
from datetime import datetime
from django.http import JsonResponse, HttpResponse
from django.shortcuts import render, redirect
from django.views.decorators.csrf import csrf_exempt
from django.core.files.storage import default_storage
from django.contrib.auth.decorators import user_passes_test, login_required
from django.contrib.auth.models import User
from django.contrib.auth import login as auth_login
from django.contrib.auth.views import LoginView
from django.urls import reverse
from .models import TeacherQuestion, StudentAnswer, Student
from .ocr_engine import run_ocr
from .text_correction import correct_text
from .grader import grade_text_combined

logger = logging.getLogger(__name__)


# ==================== ROLE-BASED LOGIN ====================

class RoleBasedLoginView(LoginView):
    """Redirects to teacher dashboard or student upload based on is_staff"""
    template_name = 'registration/login.html'

    def get_success_url(self):
        if self.request.user.is_staff:
            return reverse('teacher_dashboard')
        return reverse('student_interface')
    
class StudentLoginView(LoginView):
    """Dedicated login view for students with its own template"""
    template_name = 'registration/student_login.html'

    def get_success_url(self):
        return reverse('student_interface')


# ==================== STUDENT AUTH ====================

def student_signup(request):
    """Student self-registration"""
    error_message = None

    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '').strip()
        confirm_password = request.POST.get('confirm_password', '').strip()

        if not username or not password:
            error_message = "Username and password are required!"
        elif password != confirm_password:
            error_message = "Passwords do not match!"
        elif User.objects.filter(username=username).exists():
            error_message = "Username already taken!"
        else:
            user = User.objects.create_user(username=username, password=password)
            user.is_staff = False
            user.save()
            Student.objects.create(user=user)

            logger.info(f"New student account created: {username}")
            auth_login(request, user)
            return redirect('student_interface')

    return render(request, 'registration/signup.html', {'error_message': error_message})


def process_single_submission(question_id, image_file, user):
    """
    Helper function to process a single question-answer submission.
    Returns a dict with result or raises an exception on error.
    """
    logger.info(f"Processing submission for question_id: '{question_id}' from user: '{user.username}'")
    
    # Fetch TeacherQuestion from database
    try:
        teacher_question = TeacherQuestion.objects.get(question_id=question_id)
        expected_keywords = teacher_question.get_expected_keywords()
        logger.info(f"Question found: {teacher_question.question_text[:80]}... ({len(expected_keywords)} keywords)")
    except TeacherQuestion.DoesNotExist:
        logger.error(f"Question with ID '{question_id}' not found in database")
        raise ValueError(f"Question '{question_id}' not found")
    
    # Save uploaded image to temp path
    filename = f"temp_{image_file.name}"
    saved_path = default_storage.save(filename, image_file)
    full_path = default_storage.path(saved_path)
    logger.debug(f"Image saved to: {full_path}")
    
    try:
        # Run OCR with preprocessing and confidence filtering
        logger.info("Running OCR with preprocessing pipeline...")
        extracted_text, low_confidence_count = run_ocr(full_path)
        logger.info(f"OCR complete: extracted {len(extracted_text.split())} tokens, {low_confidence_count} low-confidence")
        
        # Correct text using SymSpell with domain vocabulary
        logger.info("Correcting text with SymSpell...")
        corrected_text = correct_text(extracted_text, domain_vocab=expected_keywords)
        logger.info(f"Text correction complete: {len(corrected_text.split())} tokens")
        
        # Get or compute model answer embedding
        model_answer_embedding = teacher_question.get_embedding()
        
        if model_answer_embedding is None:
            logger.warning(f"Question '{question_id}' has no embedding. Computing on-the-fly...")
            from .semantic_grader import compute_embedding
            import json
            
            model_answer_embedding = compute_embedding(teacher_question.model_answer)
            if model_answer_embedding is not None:
                teacher_question.model_answer_embedding = json.dumps(model_answer_embedding.tolist())
                teacher_question.save()
                logger.info(f"Saved embedding for question '{question_id}'")
        
        # Grade using combined keyword + semantic scoring
        logger.info("Grading student answer with combined scoring...")
        final_score, keyword_score, semantic_score, matched, missing = grade_text_combined(
            corrected_text,
            expected_keywords,
            model_answer_embedding,
            keyword_weight=teacher_question.keyword_weight,
            semantic_weight=teacher_question.semantic_weight
        )
        
        grade_percentage = round(final_score * 100, 2)
        keyword_percentage = round(keyword_score * 100, 2)
        semantic_percentage = round(semantic_score * 100, 2)
        
        logger.info(f"Grading complete: {grade_percentage}% (keyword: {keyword_percentage}%, semantic: {semantic_percentage}%)")
        
        # Save to StudentAnswer model
        student_answer = StudentAnswer.objects.create(
            question=teacher_question,
            question_id_ref=question_id,
            student_name=user.username,
            student_account=user,
            extracted_text=extracted_text,
            marks=grade_percentage,
            matched_keywords=','.join(sorted(matched)),
            missing_keywords=','.join(sorted(missing)),
            keyword_score=keyword_percentage,
            semantic_score=semantic_percentage
        )
        logger.info(f"Saved StudentAnswer record (ID: {student_answer.id})")
        
        # Calculate OCR warning
        total_tokens = len(extracted_text.split())
        ocr_warning = False
        if total_tokens > 0:
            low_confidence_percentage = (low_confidence_count / (total_tokens + low_confidence_count)) * 100
            ocr_warning = low_confidence_percentage > 20
        
        # Return result data
        return {
            "success": True,
            "answer_id": student_answer.id,  # Include answer ID for PDF download
            "question_id": question_id,
            "question_text": teacher_question.question_text,
            "grade": grade_percentage,
            "keyword_score": keyword_percentage,
            "semantic_score": semantic_percentage,
            "keyword_weight": teacher_question.keyword_weight,
            "semantic_weight": teacher_question.semantic_weight,
            "corrected_text": corrected_text,
            "matched": sorted(list(matched)),
            "missing": sorted(list(missing)),
            "total_keywords": len(expected_keywords),
            "matched_count": len(matched),
            "ocr_warning": ocr_warning,
            "ocr_warning_message": "OCR confidence was low. Results may be less accurate." if ocr_warning else None
        }
    
    finally:
        # Always cleanup temp file
        if os.path.exists(full_path):
            try:
                os.remove(full_path)
                logger.debug(f"Cleaned up temp file: {full_path}")
            except Exception as e:
                logger.warning(f"Failed to cleanup temp file: {e}")


@csrf_exempt
@login_required
def grade_answer(request):
    """
    Student submits one or more question-answer pairs → OCR → Correct → Grade → Save → Return results
    Supports both single submission (backward compatible) and multiple submissions
    """
    # Step 1: Validate request
    if request.method != 'POST':
        return JsonResponse({"error": "POST request required"}, status=400)
    
    # Check if this is a multi-submission request
    question_ids = request.POST.getlist('question_ids[]')
    images = request.FILES.getlist('images[]')
    
    # Backward compatibility: handle single submission
    if not question_ids:
        question_id = request.POST.get('question_id', '').strip()
        image = request.FILES.get('image')
        
        if not question_id:
            return JsonResponse({"error": "question_id is required"}, status=400)
        if not image:
            return JsonResponse({"error": "Image file required"}, status=400)
        
        question_ids = [question_id]
        images = [image]
    
    # Validate that we have matching pairs
    if len(question_ids) != len(images):
        return JsonResponse({
            "error": "Mismatch between number of questions and images",
            "questions": len(question_ids),
            "images": len(images)
        }, status=400)
    
    if len(question_ids) == 0:
        return JsonResponse({"error": "At least one question-answer pair required"}, status=400)
    
    logger.info(f"Processing {len(question_ids)} submissions from user: '{request.user.username}'")
    
    # Process each submission sequentially
    results = []
    errors = []
    
    for index, (question_id, image) in enumerate(zip(question_ids, images), start=1):
        question_id = question_id.strip()
        
        if not question_id:
            errors.append({
                "index": index,
                "question_id": None,
                "error": "Question ID is empty"
            })
            continue
        
        try:
            result = process_single_submission(question_id, image, request.user)
            result['index'] = index
            results.append(result)
            logger.info(f"Submission {index}/{len(question_ids)} completed: {result['grade']}%")
        
        except Exception as e:
            import traceback
            logger.error(f"Error processing submission {index}: {str(e)}")
            logger.error(traceback.format_exc())
            
            errors.append({
                "index": index,
                "question_id": question_id,
                "error": str(e)
            })
    
    # Prepare response
    response_data = {
        "success": len(results) > 0,
        "total": len(question_ids),
        "successful": len(results),
        "failed": len(errors),
        "results": results,
        "errors": errors
    }
    
    # For backward compatibility with single submissions
    if len(question_ids) == 1 and len(results) == 1:
        # Return single result format for single submission
        return JsonResponse(results[0])
    
    logger.info(f"Batch grading complete: {len(results)}/{len(question_ids)} successful")
    return JsonResponse(response_data)


# ==================== TEACHER INTERFACES ====================

@user_passes_test(lambda u: u.is_staff)
def teacher_dashboard(request):
    """Display all teacher questions"""
    questions = TeacherQuestion.objects.all().order_by('-created_at')
    return render(request, 'teacher/dashboard.html', {
        'questions': questions
    })


@user_passes_test(lambda u: u.is_staff)
def add_teacher_question(request):
    """Add or edit a teacher question"""
    success_message = None
    error_message = None
    
    if request.method == 'POST':
        question_id = request.POST.get('question_id', '').strip()
        question_text = request.POST.get('question_text', '').strip()
        expected_keywords = request.POST.get('expected_keywords', '').strip()
        model_answer = request.POST.get('model_answer', '').strip()
        
        if not question_id:
            error_message = "Question ID is required!"
        elif not question_text:
            error_message = "Question text is required!"
        elif not expected_keywords:
            error_message = "Expected keywords are required!"
        elif not model_answer:
            error_message = "Model answer is required!"
        else:
            try:
                question, created = TeacherQuestion.objects.update_or_create(
                    question_id=question_id,
                    defaults={
                        'question_text': question_text,
                        'expected_keywords': expected_keywords,
                        'model_answer': model_answer
                    }
                )
                
                from .semantic_grader import compute_embedding
                import json
                
                logger.info(f"Computing embedding for question '{question_id}'...")
                embedding = compute_embedding(question.model_answer)
                
                if embedding is not None:
                    question.model_answer_embedding = json.dumps(embedding.tolist())
                    question.save()
                    logger.info(f"Embedding computed and saved for question '{question_id}'")
                else:
                    logger.warning(f"Failed to compute embedding for question '{question_id}'")
                
                parsed_keywords = question.get_expected_keywords()
                
                success_message = f" Question '{question_id}' {'created' if created else 'updated'} successfully!"
                success_message += f"\n Parsed {len(parsed_keywords)} keywords: {', '.join(parsed_keywords[:10])}"
                if len(parsed_keywords) > 10:
                    success_message += f" ... (+{len(parsed_keywords) - 10} more)"
                
                logger.info(f"Teacher question saved: {question_id} ({len(parsed_keywords)} keywords)")
                
            except Exception as e:
                error_message = f"Error saving question: {str(e)}"
    
    questions = TeacherQuestion.objects.all()
    return render(request, 'teacher/add_question.html', {
        'questions': questions,
        'success_message': success_message,
        'error_message': error_message
    })


@user_passes_test(lambda u: u.is_staff)
def delete_teacher_question(request, question_id):
    """Delete a teacher question"""
    try:
        question = TeacherQuestion.objects.get(question_id=question_id)
        question.delete()
        logger.info(f"Deleted question: {question_id}")
    except TeacherQuestion.DoesNotExist:
        logger.warning(f"Question not found: {question_id}")
    
    return redirect('teacher_dashboard')


@user_passes_test(lambda u: u.is_staff)
def question_analytics(request, question_id):
    """Display detailed analytics for a specific question"""
    from django.db.models import Avg, Max, Min
    from collections import Counter
    
    try:
        teacher_question = TeacherQuestion.objects.get(question_id=question_id)
    except TeacherQuestion.DoesNotExist:
        logger.error(f"Question '{question_id}' not found for analytics")
        return redirect('teacher_dashboard')
    
    submissions = StudentAnswer.objects.filter(
        question__question_id=question_id
    ).order_by('-created_at')
    
    total_submissions = submissions.count()
    
    if total_submissions > 0:
        stats_agg = submissions.aggregate(
            avg_score=Avg('marks'),
            max_score=Max('marks'),
            min_score=Min('marks')
        )
        
        avg_score = stats_agg['avg_score'] or 0
        highest = stats_agg['max_score'] or 0
        lowest = stats_agg['min_score'] or 0
        
        passing_count = submissions.filter(marks__gte=70).count()
        failing_count = total_submissions - passing_count
        passing_percentage = (passing_count / total_submissions) * 100 if total_submissions > 0 else 0
        failing_percentage = (failing_count / total_submissions) * 100 if total_submissions > 0 else 0
    else:
        avg_score = 0
        highest = 0
        lowest = 0
        passing_count = 0
        failing_count = 0
        passing_percentage = 0
        failing_percentage = 0
    
    all_missing = []
    for submission in submissions:
        if submission.missing_keywords and submission.missing_keywords.strip():
            keywords = [k.strip() for k in submission.missing_keywords.split(',') if k.strip()]
            all_missing.extend(keywords)
    
    most_missed = Counter(all_missing).most_common(5)
    
    most_missed_with_percentage = []
    for keyword, count in most_missed:
        percentage = (count / total_submissions) * 100 if total_submissions > 0 else 0
        most_missed_with_percentage.append({
            'keyword': keyword,
            'count': count,
            'percentage': round(percentage, 1)
        })
    
    logger.info(f"Analytics loaded for question '{question_id}': {total_submissions} submissions, avg {avg_score:.1f}%")
    
    return render(request, 'teacher/analytics.html', {
        'question': teacher_question,
        'submissions': submissions,
        'stats': {
            'total': total_submissions,
            'average': round(avg_score, 1),
            'highest': round(highest, 1),
            'lowest': round(lowest, 1),
            'passing': passing_count,
            'failing': failing_count,
            'passing_percentage': round(passing_percentage, 1),
            'failing_percentage': round(failing_percentage, 1),
        },
        'most_missed': most_missed_with_percentage,
    })


# ==================== STUDENT INTERFACE ====================

@login_required
def student_interface(request):
    """Student upload page (single submission)"""
    questions = TeacherQuestion.objects.all()
    logger.debug(f"Student interface loaded with {questions.count()} available questions")
    
    return render(request, 'student/upload.html', {
        'questions': questions
    })


@login_required
def student_interface_multi(request):
    """Student upload page (multiple submissions)"""
    questions = TeacherQuestion.objects.all()
    logger.debug(f"Student multi-submission interface loaded with {questions.count()} available questions")
    
    return render(request, 'student/upload_multi.html', {
        'questions': questions
    })


def home(request):
    """Render the homepage"""
    return render(request, 'home.html')


@login_required
def download_report_card(request, answer_id):
    """
    Generate and download PDF report card for a specific student answer.
    """
    try:
        student_answer = StudentAnswer.objects.get(id=answer_id, student_account=request.user)
    except StudentAnswer.DoesNotExist:
        return JsonResponse({"error": "Submission not found or access denied"}, status=404)
    
    from .pdf_generator import generate_report_card_pdf
    
    # Prepare data for PDF generation
    submission_data = {
        'student_name': student_answer.student_name,
        'question_id': student_answer.question_id_ref,
        'question_text': student_answer.question.question_text,
        'grade': student_answer.marks,
        'keyword_score': student_answer.keyword_score,
        'semantic_score': student_answer.semantic_score,
        'keyword_weight': student_answer.question.keyword_weight,
        'semantic_weight': student_answer.question.semantic_weight,
        'matched_keywords': student_answer.matched_keywords.split(',') if student_answer.matched_keywords else [],
        'missing_keywords': student_answer.missing_keywords.split(',') if student_answer.missing_keywords else [],
        'extracted_text': student_answer.extracted_text,
        'total_keywords': len(student_answer.question.get_expected_keywords()),
        'timestamp': student_answer.created_at,
    }
    
    # Generate PDF
    pdf_data = generate_report_card_pdf(submission_data)
    
    # Create HTTP response with PDF
    response = HttpResponse(pdf_data, content_type='application/pdf')
    filename = f"report_card_{student_answer.question_id_ref}_{student_answer.created_at.strftime('%Y%m%d')}.pdf"
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    
    logger.info(f"Generated PDF report for answer ID {answer_id}")
    
    return response


@csrf_exempt
@login_required
def download_multi_report(request):
    """
    Generate and download PDF report for multiple submissions.
    Accepts JSON data with submission results.
    """
    if request.method != 'POST':
        return JsonResponse({"error": "POST request required"}, status=400)
    
    import json
    
    try:
        data = json.loads(request.body)
        submissions = data.get('submissions', [])
 
        if not submissions:
            return JsonResponse({"error": "No submissions provided"}, status=400)
        
        from .pdf_generator import generate_multi_submission_report
        
        # Generate PDF
        pdf_data = generate_multi_submission_report(submissions, request.user.username)
        
        # Create HTTP response with PDF
        response = HttpResponse(pdf_data, content_type='application/pdf')
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        filename = f"multi_submission_report_{timestamp}.pdf"
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        
        logger.info(f"Generated multi-submission PDF for {request.user.username}")
        
        return response
        
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON data"}, status=400)
    except Exception as e:
        logger.error(f"Error generating multi-report PDF: {str(e)}")
        return JsonResponse({"error": str(e)}, status=500)