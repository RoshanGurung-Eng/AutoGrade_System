import easyocr
import cv2
import numpy as np
import logging
logger = logging.getLogger(__name__)


def preprocess_image(image_path):
    """
    Complete preprocessing pipeline for handwritten text OCR.
    Returns preprocessed image as numpy array.
    
    Pipeline:
    1. Load and validate
    2. Grayscale conversion
    3. Deskewing
    4. Binarization (Otsu)
    5. Noise removal
    6. Sharpening
    """
    # Step 1: Load and validate
    img = cv2.imread(image_path)
    if img is None:
        raise ValueError(f"Failed to load image from {image_path}. File may be corrupted or invalid format.")
    
    logger.debug(f"Loaded image: {img.shape}")
    
    # Step 2: Grayscale conversion
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    logger.debug("Converted to grayscale")
    
    # Step 3: Deskewing
    try:
        # Find contours to detect skew angle
        thresh_for_contours = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
        contours, _ = cv2.findContours(thresh_for_contours, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        
        if contours:
            # Get the largest contour (likely the main text area)
            largest_contour = max(contours, key=cv2.contourArea)
            
            # Get minimum area rectangle and rotation angle
            rect = cv2.minAreaRect(largest_contour)
            angle = rect[-1]
            
            # Correct angle to be between -45 and 45 degrees
            if angle < -45:
                angle = 90 + angle
            elif angle > 45:
                angle = angle - 90
            
            # Only rotate if angle is significant (> 0.5 degrees)
            if abs(angle) > 0.5:
                # Get rotation matrix and apply rotation
                (h, w) = gray.shape
                center = (w // 2, h // 2)
                M = cv2.getRotationMatrix2D(center, angle, 1.0)
                gray = cv2.warpAffine(gray, M, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
                logger.debug(f"Deskewed by {angle:.2f} degrees")
            else:
                logger.debug("No significant skew detected")
        else:
            logger.debug("No contours found for deskewing, skipping rotation")
    except Exception as e:
        logger.warning(f"Deskewing failed: {e}. Continuing without rotation.")
    
    # Step 4: Binarization with Otsu's thresholding
    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    logger.debug("Applied Otsu binarization")
    
    # Step 5: Noise removal with morphological opening
    kernel = np.ones((2, 2), np.uint8)
    denoised = cv2.morphologyEx(binary, cv2.MORPH_OPEN, kernel, iterations=1)
    logger.debug("Applied noise removal")
    
    # Step 6: Mild sharpening
    sharpening_kernel = np.array([[-1, -1, -1],
                                   [-1,  9, -1],
                                   [-1, -1, -1]])
    sharpened = cv2.filter2D(denoised, -1, sharpening_kernel)
    logger.debug("Applied sharpening")
    
    return sharpened


def run_ocr(image_path, confidence_threshold=0.2):
    """
    Run OCR on image with preprocessing and confidence filtering.
    
    Returns:
        tuple: (high_confidence_text, low_confidence_count)
            - high_confidence_text: str, concatenated text from confident predictions
            - low_confidence_count: int, number of tokens below confidence threshold
    """
    # Preprocess the image
    preprocessed = preprocess_image(image_path)
    
    # Initialize EasyOCR reader
    reader = easyocr.Reader(['en'], gpu=False, verbose=False)
    
    # Run OCR with detail=1 to get confidence scores, paragraph=False for word-level results
    results = reader.readtext(preprocessed, detail=1, paragraph=False)
    
    logger.debug(f"OCR extracted {len(results)} text regions")
    
    # Separate high and low confidence tokens
    high_confidence_tokens = []
    low_confidence_count = 0
    
    for (bbox, text, confidence) in results:
        if confidence >= confidence_threshold:
            high_confidence_tokens.append(text)
            logger.debug(f"High confidence ({confidence:.2f}): '{text}'")
        else:
            low_confidence_count += 1
            logger.debug(f"Low confidence ({confidence:.2f}): '{text}' [FLAGGED]")
    
    # Join high confidence text
    high_confidence_text = ' '.join(high_confidence_tokens)
    
    logger.info(f"OCR complete: {len(high_confidence_tokens)} high-confidence tokens, {low_confidence_count} low-confidence tokens")
    
    return high_confidence_text, low_confidence_count